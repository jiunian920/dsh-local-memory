
"""Portable teaching implementation. Run from a workspace you control."""
import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import re
import sqlite3
import sys

import documents
from lexical import lexical_channel

VERSION = "2.0.0-preview.3"
SCHEMA = Path(__file__).with_name("schema.sql")
FIELDS = ("source", "session", "locator", "timestamp", "role", "kind", "body", "digest")
KINDS = {"transcript", "summary", "spoken", "attempt"}
SAFE_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
TOKEN = re.compile(r"(?i)\b(bearer\s+|(?:api[_-]?key|access[_-]?token|password)\s*[:=]\s*)[^\s,;]+")


def json_text(value):
    return json.dumps(value, ensure_ascii=False)


def now():
    return datetime.now(timezone.utc)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def time_value(value):
    if value in ("", None):
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(value / 1000 if abs(value) >= 1e11 else value, timezone.utc)
    if isinstance(value, str) and re.fullmatch(r"\d{10}|\d{13}", value):
        return time_value(int(value))
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamps must specify a UTC offset")
    return parsed.astimezone(timezone.utc)


def memory_epoch(value):
    if isinstance(value, str) and documents.day(value)==value:
        value += "T00:00:00+00:00"
    parsed = time_value(value)
    return parsed.timestamp() if parsed else None


def redact(text):
    return TOKEN.sub(r"\1[redacted]",text)


def label(value):
    if not SAFE_LABEL.fullmatch(value):
        raise ValueError("use a short ASCII identifier for actor and source")
    return value


def open_db(path, actor, writable=False, create=False, legacy_read=False):
    label(actor)
    path = Path(path).resolve()
    mode = "rwc" if create else "rw" if writable else "ro"
    db = sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.create_function("memory_epoch",1,memory_epoch,deterministic=True)
        if create:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA.read_text(encoding="utf-8"))
            with db:
                db.execute("INSERT OR IGNORE INTO metadata VALUES ('actor', ?)", (actor,))
                db.execute("INSERT OR IGNORE INTO metadata VALUES ('schema_version', '2')")

        metadata = dict(db.execute("SELECT key, value FROM metadata"))
        if metadata.get("actor") != actor:
            raise ValueError("database actor does not match")
        version = metadata.get("schema_version")
        if version=="1" and (writable or create):
            with writer(db):
                # Recheck inside the lock in case another writer just migrated it.
                if db.execute("SELECT value FROM metadata WHERE key='schema_version'").fetchone()[0]=="1":
                    db.execute("ALTER TABLE cards ADD COLUMN details TEXT NOT NULL DEFAULT '{}'")
                    db.execute("ALTER TABLE memory_policy ADD COLUMN pin_reason TEXT NOT NULL DEFAULT ''")
                    db.execute("ALTER TABLE memory_policy ADD COLUMN pin_marker TEXT NOT NULL DEFAULT ''")
                    db.execute("UPDATE metadata SET value='2' WHERE key='schema_version'")
        elif version!="2" and not (version=="1" and legacy_read):
            raise ValueError("database schema does not match; run upgrade for a version-1 public database")
        if writable or create:
            db.execute("CREATE INDEX IF NOT EXISTS chunk_model_digest ON chunks(model_id,digest) WHERE vector IS NOT NULL")
        return db
    except BaseException:
        db.close()
        raise


@contextmanager
def writer(db):
    db.execute("BEGIN IMMEDIATE")
    with db:
        yield


def records(handle):
    for line, raw in enumerate(handle, 1):
        if raw.strip():
            try:
                row = json.loads(raw)
            except ValueError:
                raise ValueError(f"invalid JSON at line {line}") from None
            if not isinstance(row, dict):
                raise ValueError(f"expected an object at line {line}")
            yield line, row


@contextmanager
def open_log(path):
    if path.suffix.lower() == ".zstd":
        import zstandard
        try:
            with path.open("rb") as raw:
                with zstandard.ZstdDecompressor().stream_reader(raw, read_across_frames=True) as reader:
                    with io.TextIOWrapper(reader, encoding="utf-8-sig") as stream:
                        yield stream
        except zstandard.ZstdError as exc:
            raise ValueError("unable to decode the Zstandard log") from exc
    else:
        with path.open(encoding="utf-8-sig") as stream:
            yield stream


def visible_text(content):
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        raise ValueError("unsupported message content")
    return "\n".join(
        item["text"] for item in content
        if isinstance(item, dict) and item.get("type") in ("text", "input_text", "output_text")
        and isinstance(item.get("text"), str)
    )


def dsh_rows(handle, source, wanted, preset, *, workspace=None):
    entries = records(handle)
    _, header = next(entries, (0, {}))
    if header.get("type") != "session" or header.get("version") not in (2, 3, 4):
        raise ValueError("expected a DSH v2/v3/v4 session header")
    if workspace is not None:
        cwd = header.get("cwd")
        if not isinstance(cwd, str) or not Path(cwd).is_absolute() or Path(cwd).resolve() != workspace:
            return
        if header.get("agentPreset") != preset or header.get("parentSession") or header.get("origin"):
            return
        if header.get("isSeeded") or header.get("delegationDepth", 0) != 0:
            return
        wanted = header.get("id")
        if not isinstance(wanted, str) or not wanted.strip():
            raise ValueError("missing DSH session ID")
    if header.get("id") != wanted:
        raise ValueError("DSH session ID does not match the selected import")
    if preset is not None and header.get("agentPreset") != preset:
        raise ValueError("DSH agent preset does not match the selected import")
    private_turn = False
    for line, row in entries:
        role = {"user/message": "user", "assistant/message": "assistant"}.get(row.get("type"))
        if role is None:
            continue
        data = row["data"]
        msg = data.get("message", data)
        if msg.get("role", role) != role:
            raise ValueError(f"message role does not match event at line {line}")
        origin = msg.get("source") or data.get("source")
        if role == "user" and isinstance(origin, dict) and origin.get("kind") in (
            "desktop-recall-auto", "desktop-recall-public"
        ):
            continue
        if workspace is not None:
            if role == "user":
                private_turn = origin is None or (
                    isinstance(origin, dict) and origin.get("kind") == "user" and origin.get("principal") is None
                )
            if not private_turn:
                continue
        loc = msg.get("id")
        if loc is not None and loc != "":
            locator = f"id:{loc}"
        elif row.get("seq") is not None:
            locator = f"seq:{row['seq']}"
        else:
            locator = f"line:{line}"
        yield dict(source=source, session=wanted, locator=locator, timestamp=row.get("time"),
                   role=role, kind="transcript", body=visible_text(msg["content"]))


def append_event(db, ident, operation, record):
    db.execute(
        "INSERT INTO evidence_events(recorded_at,operation,message_id,record_json) VALUES (?,?,?,?)",
        (now().isoformat(), operation, ident, json_text(record)),
    )


def derive(db, ident, body, digest):
    db.execute("DELETE FROM message_fts WHERE rowid=?", (ident,))
    db.execute("INSERT INTO message_fts(rowid,body) VALUES (?,?)", (ident, body))
    db.execute("""INSERT INTO cards(message_id,source_digest,extract) VALUES (?,?,?)
                  ON CONFLICT(message_id) DO UPDATE SET source_digest=excluded.source_digest,
                  extract=excluded.extract""",(ident,digest,body[:320]))
    db.execute("DELETE FROM chunks WHERE message_id=?", (ident,))
    for start in range(0, len(body), 180):
        chunk = body[start:start + 220]
        if chunk.strip():
            db.execute(
                "INSERT INTO chunks(message_id,start,text,digest) VALUES (?,?,?,?)",
                (ident, start, chunk, sha(chunk.encode("utf-8"))),
            )


def add(db, row):
    source = label(row["source"])
    session, locator, body = (row[k] for k in ("session", "locator", "body"))
    if any(not isinstance(x, str) or not x.strip() for x in (session, locator)):
        raise ValueError("session and locator must be nonempty strings")
    role, kind = row["role"], row["kind"]
    if role not in ("user", "assistant", "document") or kind not in KINDS:
        raise ValueError("unknown role or evidence kind")
    body = redact(body).strip()
    if not body:
        return "empty"
    timestamp = time_value(row.get("timestamp"))
    digest = sha(body.encode("utf-8"))
    values = (source, session, locator, timestamp.isoformat() if timestamp else "", role, kind, body, digest)
    old = db.execute("SELECT * FROM messages WHERE source=? AND session=? AND locator=?", values[:3]).fetchone()
    if old and tuple(old[k] for k in FIELDS) == values:
        if "details" in row:
            documents.store_details(db,old["id"],row["details"],row.get("pin_reason",""))
        return "duplicate"
    if old:
        ident = old["id"]
        db.execute("UPDATE messages SET timestamp=?,role=?,kind=?,body=?,digest=? WHERE id=?", (*values[3:], ident))
        status = "updated"
    else:
        ident = db.execute(
            "INSERT INTO messages(source,session,locator,timestamp,role,kind,body,digest) VALUES (?,?,?,?,?,?,?,?)",
            values,
        ).lastrowid
        status = "inserted"
    append_event(db, ident, status, dict(zip(FIELDS, values)))
    if not old or old["digest"] != digest:
        derive(db, ident, body, digest)
    if "details" in row:
        documents.store_details(db,ident,row["details"],row.get("pin_reason",""))
    return status


def ingest(db, entries):
    stats = dict.fromkeys(("inserted", "updated", "duplicate", "empty"), 0)
    with writer(db):
        for row in entries:
            stats[add(db, row)] += 1
    return stats


def import_rows(args):
    if args.cmd == "import-docs":
        yield from documents.read_documents(
            args.directory, label(args.source), args.diary, args.event_log, file=getattr(args, "file", None)
        )
    else:
        with open_log(args.file) as stream:
            if args.cmd == "import-dsh":
                yield from dsh_rows(
                    stream, args.source, args.session, args.preset, workspace=getattr(args, "workspace", None)
                )
            else:
                yield from (row for _, row in records(stream))


def import_signature(args):
    paths = [args.file] if hasattr(args, "file") else documents.document_paths(args.directory)
    items = []
    for path in paths:
        stat = path.stat()
        items.append((path, stat.st_ino, stat.st_size, stat.st_mtime_ns))
    return tuple(items)


def stable_import(args, signature):
    yield from import_rows(args)
    if import_signature(args) != signature:
        raise ValueError("source changed during import; retrying")


def search(db, query, limit=5, include_attempts=False, model=None, **criteria):
    query = query.strip()
    if not 1 <= len(query) <= 300:
        raise ValueError("query length must be 1 to 300 characters")
    limit = min(max(int(limit), 1), 20)
    allowed = "" if include_attempts else " AND m.kind <> 'attempt'"
    extra, params = documents.filters(db, **criteria)
    allowed += extra
    if criteria.get("diary") or criteria.get("mood"):
        mood = criteria.get("mood")
        rank = "EXISTS(SELECT 1 FROM json_each(cd.details,'$.mood') WHERE value=?) DESC," if mood else ""
        rows = db.execute(
            "SELECT m.id,m.source,m.session,m.timestamp,m.role,m.kind,cd.details,cd.extract "
            "FROM messages m JOIN cards cd ON cd.message_id=m.id WHERE 1=1"+allowed+
            f" ORDER BY {rank} memory_epoch(coalesce(json_extract(cd.details,'$.at'),m.timestamp)) DESC,m.id DESC LIMIT ?",
            (*params,*((mood,) if mood else ()),limit))
        result = []
        for row in rows:
            hit = dict(row)
            meta = json.loads(hit.pop("details"))
            hit["preview"] = meta.get("summary") or hit.pop("extract")
            hit.pop("extract",None)
            hit.update(occurred_at=meta.get("at"),mood=meta.get("mood",[]))
            if mood:
                hit["mood_match"] = "confirmed" if mood in hit["mood"] else "candidate"
                hit["mood_scope"] = "document"
                if hit["mood_match"] == "confirmed" and row["role"] == "document":
                    body = db.execute("SELECT body FROM messages WHERE id=?", (row["id"],)).fetchone()[0]
                    event = documents.feeling_for_event(body, mood, query)
                    if event:
                        _, hit["preview"], hit["feeling"] = event
                        hit["mood_scope"] = "event"
                        if hit["feeling"]["basis"] in ("第三方转述", "程序推测"):
                            hit["mood_match"] = "candidate"
                if hit["mood_match"]=="candidate":
                    hit["suggested_mood"]=meta.get("mood_candidates",[])
            result.append(hit)
        return result
    join = " LEFT JOIN cards cd ON cd.message_id=m.id" if extra else ""
    ids = lexical_channel(db, query, join, allowed, params, scope_limited=bool(allowed))
    scores = {ident: 1 / (60 + rank) for rank, ident in enumerate(ids, 1)}
    snippets = {}
    if model is not None:
        from vectors import semantic
        for rank, (ident, similarity, snippet) in enumerate(semantic(db, query, allowed, model, params), 1):
            scores[ident] = scores.get(ident, 0.0) + 1 / (60 + rank)
            snippets[ident] = (similarity, snippet)
    results = []
    current_time = now()
    if not scores:
        return []
    slots = ",".join("?" for _ in scores)
    rows = db.execute(
        "SELECT m.*, p.pinned,p.importance,p.half_life_days FROM messages m "
        f"LEFT JOIN memory_policy p ON p.message_id=m.id WHERE m.id IN ({slots})", tuple(scores)
    )
    for record in rows:
        row = dict(record)
        ident = row["id"]
        score = scores[ident]
        when = time_value(row["timestamp"])
        age = max(0, (current_time - when).total_seconds() / 86400) if when else 0
        decay = 1 if row["pinned"] else max(0.1, 2 ** (-age / (row["half_life_days"] or 90)))
        importance = row["importance"] if row["importance"] is not None else 1
        row["score"] = score * (1 + 0.15 * importance * decay)
        body = row.pop("body")
        at = max(0, body.lower().find(query.lower()) - 60)
        row["semantic_similarity"], row["preview"] = snippets.get(ident, (None, body[at:at + 360]))
        results.append(row)
    seen = set()
    unique = []
    for row in sorted(results, key=lambda x: (-x["score"], x["id"])):
        # Do not merge two speakers or evidence classes merely because their words match.
        key = (row["digest"], row["role"], row["kind"])
        if key not in seen:
            seen.add(key)
            unique.append(row)
    return unique[:limit]


def context(db, ident, radius=2):
    selected = db.execute("SELECT source,session FROM messages WHERE id=?", (ident,)).fetchone()
    if selected is None:
        return []
    rows = db.execute(
        "SELECT * FROM messages WHERE source=? AND session=? ORDER BY memory_epoch(timestamp),id", tuple(selected)
    ).fetchall()
    pos = next(i for i, row in enumerate(rows) if row["id"] == ident)
    radius = min(max(int(radius), 0), 5)
    result = []
    anchor_size = min(10000, len(rows[pos]["body"]))
    remaining = 10000 - anchor_size
    for row in rows[max(0, pos - radius):pos + radius + 1]:
        item = dict(row)
        budget = anchor_size if row["id"] == ident else remaining
        item["body"] = row["body"][:budget]
        item["truncated"] = len(item["body"]) < len(row["body"])
        if row["id"] != ident:
            remaining -= len(item["body"])
        result.append(item)
    return result


def set_policy(db, ident, pinned, importance, half_life, reason=None):
    with writer(db):
        prior = db.execute("SELECT pin_reason FROM memory_policy WHERE message_id=?",(ident,)).fetchone()
        reason = redact(reason)[:500] if reason is not None else (prior[0] if prior else "")
        db.execute("""INSERT INTO memory_policy(message_id,importance,pinned,half_life_days,pin_reason) VALUES(?,?,?,?,?)
                     ON CONFLICT(message_id) DO UPDATE SET importance=excluded.importance,pinned=excluded.pinned,
                     half_life_days=excluded.half_life_days,pin_reason=excluded.pin_reason""",
                   (ident,importance,int(pinned),half_life,reason))
        result = dict(id=ident,pinned=pinned,importance=importance,half_life_days=half_life,pin_reason=reason)
        append_event(db,ident,"policy",result)
    return result


def rebuild(db):
    with writer(db):
        db.execute("DELETE FROM message_fts")
        db.execute("DELETE FROM chunks")
        for row in db.execute("SELECT id,body,digest FROM messages ORDER BY id"):
            derive(db, *row)
    return {"derived_index": "rebuilt", "vectors": "run index to regenerate"}


def check(db):
    integrity = [row[0] for row in db.execute("PRAGMA quick_check")]
    counts = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in (
        "messages", "evidence_events", "message_fts", "cards", "chunks", "memory_policy"
    )}
    if integrity != ["ok"] or counts["messages"] != counts["message_fts"] or counts["messages"] != counts["cards"]:
        raise ValueError("integrity or derived row count check failed")
    return {"quick_check": integrity, **counts,
            "vectors": db.execute("SELECT COUNT(vector) FROM chunks").fetchone()[0]}


def backup(db, directory):
    directory.mkdir(parents=True, exist_ok=False)
    path = directory / "memory.sqlite3"
    with closing(sqlite3.connect(path)) as copy:
        db.backup(copy)
        stats = check(copy)
        copy.row_factory = sqlite3.Row
        for table in ("messages", "evidence_events"):
            with (directory / (table + ".jsonl")).open("x", encoding="utf-8", newline="\n") as out:
                for row in copy.execute(f"SELECT * FROM {table} ORDER BY id"):
                    out.write(json_text(dict(row)) + "\n")
    hashes = {p.name: sha(p.read_bytes()) for p in sorted(directory.iterdir()) if p.is_file()}
    manifest = {"created_at": now().isoformat(), "stats": stats, "sha256": hashes}
    (directory / "manifest.json").write_text(json_text(manifest) + "\n", encoding="utf-8")
    return manifest


def cli():
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--actor", required=True)
    commands = parser.add_subparsers(dest="cmd", required=True)
    for name in ("init", "upgrade", "check", "rebuild"):
        commands.add_parser(name)
    for name in ("import-jsonl", "import-dsh"):
        p = commands.add_parser(name)
        p.add_argument("file", type=Path)
        if name == "import-dsh":
            p.add_argument("--source", required=True)
            p.add_argument("--session", required=True)
            p.add_argument("--preset")
            p.add_argument("--watch", action="store_true", help="Reimport this selected log when it changes")
            p.add_argument("--model", type=Path, help="With --watch, fill vector batches in the background")
    p = commands.add_parser("import-docs")
    p.add_argument("directory", type=Path)
    p.add_argument("--source",required=True)
    p.add_argument("--diary",action="store_true")
    p.add_argument("--event-log",action="store_true")
    p.add_argument("--watch", action="store_true", help="Reimport this selected directory when it changes")
    p.add_argument("--model", type=Path, help="With --watch, fill vector batches in the background")
    p = commands.add_parser("sync", help="Follow selected private sessions and documents")
    p.add_argument("config", type=Path)
    p.add_argument("--model", type=Path)
    p.add_argument("--once", action="store_true", help="Run one pass and exit")
    p = commands.add_parser("topics")
    p.add_argument("file",type=Path)
    p = commands.add_parser("directory")
    p.add_argument("view",choices=documents.VIEWS)
    p.add_argument("--topic")
    p.add_argument("--limit",type=int,default=30)
    p = commands.add_parser("search")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--include-attempts", action="store_true")
    p.add_argument("--topic")
    p.add_argument("--date-from")
    p.add_argument("--date-to")
    p.add_argument("--mood")
    p.add_argument("--diary",action="store_true")
    p.add_argument("--model", type=Path)
    p = commands.add_parser("context")
    p.add_argument("id", type=int)
    p.add_argument("--radius", type=int, default=2)
    p = commands.add_parser("associate", help="Recall one historical quote or an adjacent turn")
    cue = p.add_mutually_exclusive_group(required=True)
    cue.add_argument("query", nargs="?")
    cue.add_argument("--before", type=int)
    cue.add_argument("--after", type=int)
    p.add_argument("--model", type=Path)
    p = commands.add_parser("policy")
    p.add_argument("id", type=int)
    p.add_argument("--pinned", action="store_true")
    p.add_argument("--reason")
    p.add_argument("--importance", type=float, default=1)
    p.add_argument("--half-life", type=float, default=90)
    p = commands.add_parser("backup")
    p.add_argument("directory", type=Path)
    p = commands.add_parser("index")
    p.add_argument("--model", type=Path, required=True)
    args = parser.parse_args()
    if args.cmd in ("import-docs", "import-dsh") and args.model and not args.watch:
        parser.error("--model for imports requires --watch")
    if args.cmd == "init":
        args.db.parent.mkdir(parents=True, exist_ok=True)
    writable = args.cmd in ("sync", "upgrade", "index", "rebuild", "policy", "import-jsonl", "import-dsh", "import-docs", "topics")
    with closing(open_db(args.db,args.actor,writable,args.cmd=="init",
                         legacy_read=args.cmd in ("backup","check"))) as db:
        if args.cmd == "sync" or getattr(args, "watch", False):
            from sync_sources import follow
            follow(db, args)
            return
        if args.cmd in ("import-jsonl", "import-dsh", "import-docs"):
            result = ingest(db, import_rows(args))
        elif args.cmd == "topics":
            result = documents.import_topics(db,args.file)
        elif args.cmd == "directory":
            with db:
                db.execute("BEGIN")
                result = documents.directory(db,args.view,args.topic,args.limit)
        elif args.cmd == "search":
            with db:
                db.execute("BEGIN")
                model = None
                if args.model is not None:
                    from vectors import Embedder
                    model = Embedder(args.model)
                result = search(db, args.query, args.limit, args.include_attempts, model,
                                topic=args.topic,date_from=args.date_from,date_to=args.date_to,mood=args.mood,diary=args.diary)
        elif args.cmd == "associate":
            import association
            with db:
                db.execute("BEGIN")
                if args.query is not None:
                    model = None
                    if args.model:
                        from vectors import Embedder
                        model = Embedder(args.model)
                    result = association.find(db, args.query, model)
                elif args.before is not None:
                    result = association.adjacent(db, args.before, "before")
                else:
                    result = association.adjacent(db, args.after, "after")
        elif args.cmd == "context":
            result = context(db, args.id, args.radius)
        elif args.cmd == "policy":
            result = set_policy(db, args.id, args.pinned, args.importance, args.half_life, args.reason)
        elif args.cmd == "backup":
            result = backup(db, args.directory)
        elif args.cmd == "index":
            from vectors import index
            result = index(db, args.model)
        elif args.cmd == "rebuild":
            result = rebuild(db)
        else:
            result = check(db)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        cli()
    except (OSError, ValueError, KeyError, TypeError, ImportError, sqlite3.Error) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
