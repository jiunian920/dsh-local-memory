"""Create a fictional two-session database and local MCP configuration examples."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

from memory import VERSION, dsh_rows, ingest, open_db, open_log, search
from association import find

ROOT = Path(__file__).resolve().parent
DEMO = ROOT / "runtime" / "demo"
DATABASE = DEMO / "memory.sqlite3"


def sample_rows():
    for letter in ("a", "b"):
        fixture = ROOT / "examples" / f"session-{letter}.jsonl"
        with open_log(fixture) as stream:
            yield from dsh_rows(stream, "desktop", f"demo-session-{letter}", "demo-private")


def main():
    DEMO.mkdir(parents=True, exist_ok=True)
    # Give the sync example a workspace-bound, fictional source, without replacing user edits.
    for letter in ("a", "b"):
        session = DEMO / "sessions" / f"demo-session-{letter}" / "session.v4.jsonl"
        if not session.exists():
            session.parent.mkdir(parents=True, exist_ok=True)
            lines = (ROOT / "examples" / f"session-{letter}.jsonl").read_text(encoding="utf-8").splitlines()
            lines[0] = json.dumps({**json.loads(lines[0]), "cwd": str(DEMO)})
            session.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with closing(open_db(DATABASE, "demo", writable=True, create=True)) as db:
        stats = ingest(db, sample_rows())
        quote = find(db, "青色风筝")
        hit = next(
            item for item in search(db, "青色风筝", limit=20)
            if item["session"] == "demo-session-a"
        )
        question = "之前说好每周几检查离线备份？"
        answers = search(db, question)

    server = {
        "command": sys.executable,
        "args": ["-X", "utf8", str(ROOT / "mcp_server.py"), "--db", str(DATABASE), "--actor", "demo"],
    }
    for name, config in (
        ("claude_desktop_config.example.json", server),
        ("cursor-mcp.example.json", {"type": "stdio", **server}),
    ):
        payload = {"mcpServers": {"local-memory": config}}
        (DEMO / name).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    print(f"来时路 v{VERSION} · 演示库：{DATABASE}")
    if quote:
        print(f"自然联想 · #{quote['id']} · {quote['role']} · {quote['session']} · {quote['excerpt']}")
    print(f"本次新增 {stats['inserted']} 条，跳过重复 {stats['duplicate']} 条。")
    print(f"检索「青色风筝」命中旧会话 {hit['session']}，记录 #{hit['id']}。")
    if answers:
        print(f"换个问法「{question}」→ {answers[0]['preview']}")
    print(f"Claude Desktop 和 Cursor 的配置示例已写入：{DEMO}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, sqlite3.Error, ValueError) as exc:
        print(f"演示启动失败：{exc}", file=sys.stderr)
        raise SystemExit(1)
