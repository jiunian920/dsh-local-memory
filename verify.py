
"""Use a fresh temporary directory and fictional fixtures to verify reconstruction."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from memory import VERSION, ingest, open_db, search

HERE = Path(__file__).resolve().parent


def verify_watch(root, db, python, run, zstd):
    directory = root / "watched-documents"
    directory.mkdir()
    document = directory / "notes.md"
    document.write_text("紫贝壳试验笔记", encoding="utf-8")
    log = root / ("watch.jsonl.zstd" if zstd else "watch.jsonl")
    encode = str.encode
    if zstd:
        import zstandard
        encoder = zstandard.ZstdCompressor()
        encode = lambda text: encoder.compress(text.encode())

    def event(marker, ident, source=None):
        data = {"role": "user", "id": ident, "content": marker}
        if source:
            data["source"] = {"kind": source}
        return json.dumps({"type": "user/message", "data": data}) + "\n"

    header = {"type": "session", "id": "watch-session", "version": 4, "agentPreset": "demo-private"}
    original = encode(json.dumps(header) + "\n" + event("金丝雀同步初始", "old"))
    log.write_bytes(original)
    source = ("import-dsh", log, "--source", "watch-dsh", "--session", header["id"],
              "--preset", header["agentPreset"])
    command = [*python, "memory.py", "--db", str(db), "--actor", "demo"]
    stderr = root / "watch-stderr"

    def await_result(action):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            if result := action():
                return result
            time.sleep(0.1)
        raise TimeoutError("watch did not observe the expected transition")

    with stderr.open("wb") as errors:
        processes = [
            subprocess.Popen([*command, *map(str, args), "--watch"], cwd=HERE,
                             stdout=subprocess.DEVNULL, stderr=errors)
            for args in (source, ("import-docs", directory, "--source", "watch-docs"))
        ]
        try:
            doc_id = await_result(lambda: run("search", "紫贝壳试验笔记"))[0]["id"]
            old_id = await_result(lambda: run("search", "金丝雀同步初始"))[0]["id"]
            appended = event("珊瑚藤刚刚写入", "new")
            with log.open("ab") as stream:
                stream.write(encode(appended + "{\n"))
            await_result(lambda: b"invalid JSON" in stderr.read_bytes())
            assert not run("search", "珊瑚藤刚刚写入")
            log.write_bytes(original + encode(appended + event("旧引文不能再归档", "hint", "desktop-recall-auto")))
            document.write_text("青石板试验笔记", encoding="utf-8")
            assert await_result(lambda: run("search", "珊瑚藤刚刚写入"))[0]["session"] == "watch-session"
            assert await_result(lambda: run("search", "青石板试验笔记"))[0]["id"] == doc_id
            assert run("search", "金丝雀同步初始")[0]["id"] == old_id
            assert not run("search", "旧引文不能再归档")
        finally:
            for process in processes:
                if process.poll() is None:
                    process.terminate()
                process.wait(timeout=5)
    assert run(*source)["duplicate"] == 2


def verify_lexical(root):
    def record(i, body, topic="home", kind="transcript"):
        return dict(source="test", session="test", locator=str(i), body=body,
                    role="user", kind=kind, details={"topics": [topic]})

    with closing(open_db(root / "scope.sqlite3", "demo", create=True)) as db:
        ingest(db, [record(1, "茶杯放在窗边。"), record(2, "窗边摆着青瓷花瓶。"),
                    record(3, "后来把青瓷花瓶换到阳台。")])
        assert search(db, "茶杯是什么颜色？")[0]["id"] == 1
        assert not search(db, "马车是什么颜色？")
        queries = ["青瓷花瓶", "之前青瓷花瓶放在什么地方？", "茶杯是什么颜色？"]
        expected = [[row["id"] for row in search(db, q, topic="home")] for q in queries]
        assert all(expected)
        ingest(db, [record(i, f"茶杯是绿色，青瓷花瓶放在窗边。{i}", topic="work") for i in range(4, 180)])
        ingest(db, [record(180, "茶杯是什么颜色？", kind="attempt")])
        assert expected == [[row["id"] for row in search(db, q, topic="home")] for q in queries]


def verify_sync(root, db, python, run, model):
    sessions = root / "sessions"
    sessions.mkdir()
    source = dict(type="dsh", source="desk", directory="sessions", workspace=".", preset="private")
    config = root / "sync.json"
    config.write_text(json.dumps({"actor": "demo", "sources": [source]}), encoding="utf-8")

    def write_session(name, preset="private", cwd=root):
        folder = sessions / name
        folder.mkdir()
        lines = [dict(type="session", version=4, id=name, agentPreset=preset, cwd=str(cwd))]
        for role, origin, text in [
            ("user", "user", name + " 海盐灯塔放在窗边。"),
            ("user", "desktop-recall-auto", "引文过滤"),
            ("assistant", None, "私人回复标记"),
            ("user", "qq-direct", "外部会话标记"),
            ("assistant", None, "外部回复标记"),
        ]:
            data = dict(id=str(len(lines)), role=role, content=text)
            if origin:
                data["source"] = {"kind": origin}
            lines.append({"type": role + "/message", "time": "2025-02-01T08:00:00Z", "data": data})
        (folder / "session.v4.jsonl").write_text("".join(json.dumps(row) + "\n" for row in lines), encoding="utf-8")

    write_session("session-first")
    write_session("session-foreign", preset="other")
    write_session("session-elsewhere", cwd=sessions)
    command = [*python, "memory.py", "--db", str(db), "--actor", "demo", "sync", str(config), "--once"]
    if model:
        command += ["--model", str(model)]
    before = run("check")["messages"]
    subprocess.run(command, cwd=HERE, check=True, stdout=subprocess.PIPE, timeout=30)
    assert run("check")["messages"] == before + 2
    write_session("session-second")
    subprocess.run(command, cwd=HERE, check=True, stdout=subprocess.PIPE, timeout=30)
    assert run("check")["messages"] == before + 4
    with closing(open_db(db, "demo")) as connection:
        rows = connection.execute("SELECT session,body FROM messages WHERE source='desk'").fetchall()
        assert {row["session"] for row in rows} == {"session-first", "session-second"}
        assert all("海盐灯塔" in row["body"] or row["body"] == "私人回复标记" for row in rows)
        if model:
            assert connection.execute("SELECT count(*) FROM chunks c JOIN messages m ON m.id=c.message_id "
                                      "WHERE m.source='desk' AND c.vector IS NOT NULL").fetchone()[0] == 4


def verify(model, zstd, desktop=False):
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
        for question in ("你还记得青色风筝那次约定吗？", "之前说好每周几检查离线备份？", "我们之前约定的验收用语是什么？"):
            assert run("search", question)[0]["id"] == 1
        assert run("import-jsonl", "examples/normalized.jsonl")["inserted"] == 2
        # The summary also contains “检查离线备份”. Keep the original agreement in the first two hits.
        assert 1 in [hit["id"] for hit in run("search", "之前说好每周几检查离线备份？", "--limit", 2)]
        assert run("search", "风筝")[0]["id"] == 1
        assert run("search", "青色风筝")[0]["session"] == "demo-session-a"
        assert not run("search", "工具输出哨兵")
        assert not run("search", "失败发言标记")
        assert run("search", "失败发言标记", "--include-attempts")[0]["kind"] == "attempt"
        assert all(row["session"] == "demo-session-a" for row in run("context", 1))
        quote = run("associate", "青色风筝")
        assert quote["id"] == 1 and quote["role"] == "user" and "每周三" in quote["excerpt"]
        assert run("associate", "--after", 1)["id"] == 2
        assert run("associate", "--before", 1) is None
        assert run("associate", "--after", 2) is None
        assert run("associate", "失败发言标记") is None
        assert run("associate", "演示资料") is None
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
            # Force the no-lexical-hit path, exercising the existing vector store.
            assert run("associate", "企鹅飞船", "--model", model) is None

        diary = ("import-docs", "examples/diary", "--source", "journal", "--diary", "--event-log")
        assert run(*diary)["inserted"] == 1
        assert run(*diary)["duplicate"] == 1
        sad = run("search", "幼苗", "--mood", "难过")[0]
        happy = run("search", "重种", "--mood", "开心")[0]
        assert sad["mood_scope"] == happy["mood_scope"] == "event"
        assert sad["feeling"]["episode"] == happy["feeling"]["episode"]
        assert sad["feeling"]["line"] != happy["feeling"]["line"]
        assert sad["feeling"]["words"] == "有点心疼" and "松了口气" not in sad["preview"]
        assert happy["feeling"]["aspect"] == "朋友的陪伴" and "心疼" not in happy["preview"]
        assert run("search", "按情绪查", "--mood", "期待")[0]["mood_scope"] == "document"

        more = root / "neighbors.jsonl"
        rows = [
            ("user", "夜空里的纸飞机。", "transcript"),
            ("user", "Time sampled while preparing turn 4, step 1: 2026-01-02T19:00:00Z", "transcript"),
            ("assistant", "明天再折一架。", "transcript"),
            ("user", "晚安", "transcript"),
            ("assistant", "这条发送失败。", "attempt"),
            ("user", "后来的纸飞机。", "transcript"),
        ]
        more.write_text("".join(json.dumps(dict(
            source="desktop", session="night", locator=str(i), kind=kind, role=role, body=body,
            timestamp=f"2026-01-02T19:00:0{i}Z"
        )) + "\n" for i, (role, body, kind) in enumerate(rows)), encoding="utf-8")
        run("import-jsonl", more)
        anchor = run("associate", "明天再折")["id"]
        assert run("associate", "--before", anchor)["excerpt"] == rows[0][1]
        short = run("associate", "--after", anchor)
        assert short["excerpt"] == "晚安" and run("associate", "--after", short["id"]) is None
        assert run("associate", "纸飞机")["mention"] is True

        requests = [
            {"id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                        "clientInfo": {"name": "smoke", "version": "1"}}},
            {"method": "notifications/initialized"},
            {"id": 2, "method": "tools/list"},
            {"id": 3, "method": "tools/call",
             "params": {"name": "search_memory", "arguments": {"query": "你还记得青色风筝那次约定吗？"}}},
            {"id": 4, "method": "tools/call",
             "params": {"name": "read_memory_context", "arguments": {"id": 1}}},
            {"id": 5, "method": "tools/call",
             "params": {"name": "search_memory", "arguments": {"query": "青色风筝", "associate": True}}},
            {"id": 6, "method": "tools/call",
             "params": {"name": "read_memory_context", "arguments": {"id": anchor, "neighbor": "after"}}},
            {"id": 7, "method": "tools/call",
             "params": {"name": "search_memory", "arguments": {"query": "重种", "mood": "开心"}}},
            {"id": 8, "method": "tools/call",
             "params": {"name": "search_memory", "arguments": {"query": "演示", "associate": True, "actor": "other"}}},
        ]
        packet_stream = "\n".join(json.dumps({"jsonrpc": "2.0", **m}) for m in requests) + "\n"
        reply = subprocess.run(
            [*python, "mcp_server.py", "--db", str(db), "--actor", "demo"], cwd=HERE,
            input=packet_stream, encoding="utf-8", check=True, capture_output=True,
        )
        packets = [json.loads(line) for line in reply.stdout.splitlines()]
        assert len(packets) == 8 and all("result" in packet for packet in packets[:-1])
        assert packets[0]["result"]["serverInfo"]["version"] == VERSION
        assert len(packets[1]["result"]["tools"]) == 3
        assert json.loads(packets[4]["result"]["content"][0]["text"]) == quote
        assert json.loads(packets[5]["result"]["content"][0]["text"]) == short
        assert json.loads(packets[6]["result"]["content"][0]["text"])[0]["feeling"] == happy["feeling"]
        assert packets[7]["error"]["code"] == -32602
        assert json.loads(packets[2]["result"]["content"][0]["text"])[0]["session"] == "demo-session-a"
        verify_watch(root, db, python, run, zstd)
        verify_lexical(root)
        verify_sync(root, db, python, run, model)
        if desktop:
            subprocess.run(["node", "verify_desktop.mjs", sys.executable, str(db)], cwd=HERE, check=True, timeout=15)
        print(f"PASS {VERSION}: cross-session archive, replay, rollback, evidence, rebuild, restore, association, event moods, MCP; "
              f"scoped lexical, sync watch, multiframe-zstd={zstd}, vectors={model is not None}, desktop={desktop}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path)
    parser.add_argument("--zstd", action="store_true")
    parser.add_argument("--desktop", action="store_true", help="Replay DSH event hooks with Node.js")
    options = parser.parse_args()
    verify(options.model.resolve() if options.model is not None else None, options.zstd, options.desktop)
