
"""Use a fresh temporary directory and fictional fixtures to verify reconstruction."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def verify(model, zstd):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        db = root / "new.sqlite3"
        python = [sys.executable, "-B", "-X", "utf8"]

        def run(*args, path=db, status=0):
            command = [*python, "memory.py", "--db", str(path), "--actor", "demo", *map(str, args)]
            result = subprocess.run(command, cwd=HERE, capture_output=True, encoding="utf-8")
            if result.returncode != status:
                raise RuntimeError(result.stderr or f"unexpected exit code {result.returncode}")
            return json.loads(result.stdout) if status == 0 else result.stderr

        assert run("init")["messages"] == 0
        a = ("import-dsh", "examples/session-a.jsonl", "--source", "desktop",
             "--session", "demo-session-a", "--preset", "demo-private")
        assert run(*a)["inserted"] == 2
        assert run(*a)["duplicate"] == 2
        assert "does not match" in run(*a[:-1], "wrong-preset", status=1)

        session_b = HERE / "examples/session-b.jsonl"
        if zstd:
            import zstandard
            compressed = root / "session-b.jsonl.zstd"
            encoder = zstandard.ZstdCompressor()
            compressed.write_bytes(b"".join(encoder.compress(line) for line in session_b.read_bytes().splitlines(keepends=True)))
            session_b = compressed
        assert run("import-dsh", session_b, "--source", "desktop", "--session", "demo-session-b")["inserted"] == 2
        assert run("import-jsonl", "examples/normalized.jsonl")["inserted"] == 2
        assert run("search", "风筝")[0]["id"] == 1
        assert run("search", "青色风筝")[0]["session"] == "demo-session-a"
        assert not run("search", "工具输出哨兵")
        assert not run("search", "失败发言标记")
        assert run("search", "失败发言标记", "--include-attempts")[0]["kind"] == "attempt"
        assert all(row["session"] == "demo-session-a" for row in run("context", 1))
        assert run("policy", 1, "--pinned", "--importance", 3)["pinned"]

        broken = root / "broken.jsonl"
        example = (HERE / "examples/normalized.jsonl").read_text(encoding="utf-8").splitlines()[0]
        payload = json.loads(example)
        payload["locator"] = "rollback-should-leave-no-row"
        broken.write_text(json.dumps(payload) + "\n{\n", encoding="utf-8")
        run("import-jsonl", broken, status=1)
        assert run("check")["messages"] == 6

        saved = root / "backup"
        snapshot = run("backup", saved)
        assert snapshot["stats"]["messages"] == 6
        for name, digest in snapshot["sha256"].items():
            assert hashlib.sha256((saved / name).read_bytes()).hexdigest() == digest
        assert run("search", "青色风筝", path=saved / "memory.sqlite3")[0]["id"] == 1
        run("rebuild")
        assert run("check")["evidence_events"] == 7
        assert run("search", "青色风筝")[0]["id"] == 1

        if model is not None:
            assert run("index", "--model", model)["indexed"] == 6
            assert run("index", "--model", model)["indexed"] == 0
            hits = run("search", "如何定期核对离线档案？", "--model", model)
            assert any(hit["semantic_similarity"] is not None for hit in hits)

        requests = [
            {"id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                        "clientInfo": {"name": "smoke", "version": "1"}}},
            {"method": "notifications/initialized"},
            {"id": 2, "method": "tools/list"},
            {"id": 3, "method": "tools/call",
             "params": {"name": "search_memory", "arguments": {"query": "青色风筝"}}},
            {"id": 4, "method": "tools/call",
             "params": {"name": "read_memory_context", "arguments": {"id": 1}}},
        ]
        packet_stream = "\n".join(json.dumps({"jsonrpc": "2.0", **m}) for m in requests) + "\n"
        reply = subprocess.run(
            [*python, "mcp_server.py", "--db", str(db), "--actor", "demo"], cwd=HERE,
            input=packet_stream, encoding="utf-8", check=True, capture_output=True,
        )
        packets = [json.loads(line) for line in reply.stdout.splitlines()]
        assert len(packets) == 4 and all("result" in packet for packet in packets)
        assert json.loads(packets[2]["result"]["content"][0]["text"])[0]["session"] == "demo-session-a"
        print(f"PASS: cross-session archive, replay, rollback, evidence, rebuild, restore, MCP; "
              f"multiframe-zstd={zstd}, vectors={model is not None}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path)
    parser.add_argument("--zstd", action="store_true")
    options = parser.parse_args()
    verify(options.model.resolve() if options.model is not None else None, options.zstd)
