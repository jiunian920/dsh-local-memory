"""Follow explicitly configured sources, independently of read-only MCP sessions."""

import json
import sqlite3
import sys
import time
from types import SimpleNamespace

from documents import document_paths
from memory import import_signature, ingest, json_text, label, now, stable_import


def load_sources(config, actor):
    settings = json.loads(config.read_text(encoding="utf-8-sig"))
    if not isinstance(settings, dict) or settings.get("actor") != actor:
        raise ValueError("sync configuration actor does not match")
    sources = settings.get("sources")
    if not isinstance(sources, list) or not sources:
        raise ValueError("expected a nonempty list of sources")
    selected = []
    seen = set()
    for item in sources:
        if not isinstance(item, dict):
            raise ValueError("expected a source object")
        source = label(item["source"])
        if source in seen:
            raise ValueError("each directory needs a distinct source label")
        seen.add(source)
        if not isinstance(item.get("directory"), str) or not item["directory"].strip():
            raise ValueError("expected a directory")
        directory = (config.parent / item["directory"]).resolve()
        if item["type"] == "dsh":
            if not all(isinstance(item.get(k), str) and item[k].strip() for k in ("preset", "workspace")):
                raise ValueError("DSH sources require a private preset and workspace")
            selected.append(
                SimpleNamespace(
                    cmd="sessions",
                    directory=directory,
                    source=source,
                    preset=item["preset"],
                    workspace=(config.parent / item["workspace"]).resolve(),
                )
            )
        elif item["type"] in ("documents", "diary"):
            if type(item.get("event_log", False)) is not bool:
                raise ValueError("event_log must be a boolean")
            selected.append(
                SimpleNamespace(
                    cmd="import-docs",
                    directory=directory,
                    source=source,
                    diary=item["type"] == "diary",
                    event_log=item.get("event_log", False),
                    per_file=True,
                )
            )
        else:
            raise ValueError("unknown sync source type")
    return selected


def files_for(source):
    if getattr(source, "per_file", False):
        for path in document_paths(source.directory):
            yield SimpleNamespace(**vars(source), file=path)
        return
    if source.cmd != "sessions":
        yield source
        return
    directory = source.directory
    if not directory.is_dir():
        raise FileNotFoundError("session directory unavailable")
    for path in sorted(directory.rglob("session.v*.jsonl*")):
        if not path.name.endswith((".jsonl", ".jsonl.zstd")):
            continue
        if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(directory):
            yield SimpleNamespace(
                cmd="import-dsh",
                file=path,
                source=source.source,
                session=None,
                preset=source.preset,
                workspace=source.workspace,
            )


def sync_pass(db, sources, previous):
    current = {}
    failures = 0
    for source in sources:
        try:
            for item in files_for(source):
                try:
                    key = (item.source, item.file if hasattr(item, "file") else item.directory)
                    signature = import_signature(item)
                    if previous.get(key) != signature:
                        stats = ingest(db, stable_import(item, signature))
                        print(
                            json_text({"synchronized_at": now().isoformat(), "source": item.source, **stats}),
                            flush=True,
                        )
                    current[key] = signature
                except (
                    OSError,
                    ValueError,
                    KeyError,
                    TypeError,
                    AttributeError,
                    sqlite3.Error,
                    ImportError,
                ) as exc:
                    failures += 1
                    print(
                        f"Sync pending ({source.source}): {type(exc).__name__}: {exc}",
                        file=sys.stderr,
                        flush=True,
                    )
        except OSError as exc:
            failures += 1
            print(f"Source unavailable ({source.source}): {exc}", file=sys.stderr, flush=True)
    return current, failures


def follow(db, args):
    if args.cmd == "sync":
        sources = load_sources(args.config, args.actor)
    else:
        label(args.source)
        sources = [args]
    previous = {}
    model = None
    try:
        while True:
            start = time.monotonic()
            previous, failures = sync_pass(db, sources, previous)
            if args.model:
                from vectors import Embedder, index_batch

                try:
                    if model is None:
                        model = Embedder(args.model)
                    written, _ = index_batch(db, model)
                    if written:
                        print(json_text({"indexed": written}), flush=True)
                except (ImportError, OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
                    print(f"Index pending: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
                    failures += 1
            if getattr(args, "once", False):
                if failures:
                    raise ValueError("one or more sources or vector batches are pending")
                print(json_text({"checked_at": now().isoformat(), "files_checked": len(previous)}), flush=True)
                return
            time.sleep(max(0.2, 3 - (time.monotonic() - start)))
    except KeyboardInterrupt:
        return
