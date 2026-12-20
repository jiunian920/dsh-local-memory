
"""Optional CPU embeddings with fixed public assets and reproducible IDs."""
from contextlib import closing
import hashlib
import os
from pathlib import Path
import tempfile
import urllib.request

REPO = "Xenova/paraphrase-multilingual-MiniLM-L12-v2"
REVISION = "2c4055b12046f11709e9df2c122e59ffbdc2f900"
FILES = {
    "onnx/model_quantized.onnx": "66fc00f5f29afcaff34092e1bdd20008ca3918265a82fb9695a551e510cc4ebc",
    "tokenizer.json": "b60b6b43406a48bf3638526314f3d232d97058bc93472ff2de930d43686fa441",
}
MODEL_ID = f"{REPO}@{REVISION}:q8-mean-l2-256-le-f32-v1"
VECTOR_BATCH_SIZE = 1536


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(folder):
    for name, expected in FILES.items():
        target = folder / name
        if target.is_file() and digest(target) == expected:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{name}"
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
            temporary = Path(out.name)
            try:
                with closing(urllib.request.urlopen(url, timeout=120)) as response:
                    while block := response.read(1024 * 1024):
                        out.write(block)
                out.close()
                if digest(temporary) != expected:
                    raise ValueError(f"SHA-256 mismatch for {name}")
                os.replace(temporary, target)
            finally:
                out.close()
                temporary.unlink(missing_ok=True)


class Embedder:
    def __init__(self, folder):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        for name, expected in FILES.items():
            if digest(folder / name) != expected:
                raise ValueError(f"SHA-256 mismatch for {name}")
        self.np = np
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(folder / "onnx/model_quantized.onnx"),
                                            sess_options=options, providers=["CPUExecutionProvider"])
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        pad_id = self.tokenizer.token_to_id("<pad>")
        if pad_id is None:
            raise ValueError("expected a tokenizer with <pad>")
        self.tokenizer.enable_truncation(max_length=256)
        self.tokenizer.enable_padding(pad_id=pad_id, pad_token="<pad>")

    def encode(self, texts):
        np = self.np
        tokens = self.tokenizer.encode_batch(texts)
        arrays = {
            "input_ids": np.asarray([t.ids for t in tokens], dtype=np.int64),
            "attention_mask": np.asarray([t.attention_mask for t in tokens], dtype=np.int64),
            "token_type_ids": np.asarray([t.type_ids for t in tokens], dtype=np.int64),
        }
        output = self.session.run(None, {x.name: arrays[x.name] for x in self.session.get_inputs()})[0]
        if output.ndim == 3:
            mask = arrays["attention_mask"][..., None]
            output = (output * mask).sum(axis=1) / np.maximum(mask.sum(axis=1), 1)
        if output.ndim != 2 or not np.isfinite(output).all():
            raise ValueError("invalid embedding output")
        return (output / np.maximum(np.linalg.norm(output, axis=1, keepdims=True), 1e-9)).astype("<f4")


def index_batch(db, model, before=None):
    """Compute outside the write transaction. A replaced chunk must keep its new contents."""
    from memory import writer

    bound = "" if before is None else " AND rowid < ?"
    params = (MODEL_ID,) if before is None else (MODEL_ID, before)
    batch = db.execute(
        "SELECT rowid,message_id,start,text,digest FROM chunks WHERE (vector IS NULL OR model_id IS NOT ?)"
        + bound + " ORDER BY rowid DESC LIMIT 24", params
    ).fetchall()
    if not batch:
        return 0, None

    cache = {}
    for key in {row["digest"] for row in batch}:
        prior = db.execute("SELECT vector FROM chunks WHERE model_id=? AND digest=? "
                           "AND vector IS NOT NULL LIMIT 1", (MODEL_ID, key)).fetchone()
        if prior:
            cache[key] = prior[0]
    unknown = {r["digest"]: r["text"] for r in batch if r["digest"] not in cache}
    if unknown:
        cache.update((key, value.tobytes()) for key, value in zip(unknown, model.encode(list(unknown.values()))))
    with writer(db):
        written = db.executemany(
            "UPDATE chunks SET vector=?,model_id=? WHERE message_id=? AND start=? AND digest=? "
            "AND (vector IS NULL OR model_id IS NOT ?)",
            ((cache[r["digest"]], MODEL_ID, r["message_id"], r["start"], r["digest"], MODEL_ID) for r in batch),
        ).rowcount
    return written, batch[-1]["rowid"]


def index(db, folder):
    model = Embedder(folder)
    indexed = 0
    before = None
    while True:
        written, before = index_batch(db, model, before)
        indexed += written
        if before is None:
            return {"indexed": indexed, "model_id": MODEL_ID}


def semantic(db, query, allowed, model, params=(), *, offsets=False):
    np = model.np
    vector = model.encode([query])[0]
    cursor = db.execute(
        "SELECT c.message_id,c.start,c.vector FROM chunks c JOIN messages m ON m.id=c.message_id "
        "LEFT JOIN cards cd ON cd.message_id=m.id WHERE c.model_id=? AND c.vector IS NOT NULL"+
        allowed+" ORDER BY c.message_id,c.start", (MODEL_ID,*params)
    )
    best = {}
    while rows := cursor.fetchmany(VECTOR_BATCH_SIZE):
        width = len(vector) * np.dtype("<f4").itemsize
        if any(len(row["vector"]) != width for row in rows):
            raise ValueError("vector size does not match the embedding model")
        matrix = np.frombuffer(b"".join(row["vector"] for row in rows), dtype="<f4").reshape(len(rows), len(vector))
        similarities = np.einsum("ij,j->i",matrix,vector)
        for index in np.flatnonzero(similarities >= 0.25):
            row = rows[int(index)]
            ident, score = row["message_id"], float(similarities[index])
            if ident not in best or score > best[ident][0]:
                best[ident] = (score,row["start"])
    results = []
    for ident,(score,start) in sorted(best.items(),key=lambda hit:hit[1][0],reverse=True)[:80]:
        snippet = db.execute("SELECT text FROM chunks WHERE message_id=? AND start=?",(ident,start)).fetchone()[0]
        results.append((ident, score, start, snippet) if offsets else (ident, score, snippet))
    return results


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Download and verify two public model files")
    parser.add_argument("folder", type=Path)
    download(parser.parse_args().folder)
