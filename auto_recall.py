"""One local, read-only lookup. Only short, defensible source quotes can leave this worker."""

from contextlib import closing
import hashlib
import json
import re
import sqlite3
import sys
from datetime import datetime, timezone, timedelta
from time import perf_counter

import association
from lexical import lexical_channel
from memory import open_db, time_value, label

STOP = set(
    "今天 昨天 之前 上次 那天 当时 时候 的时 现在 这次 那次 一下 有点 一点 这个 那个 我们 你们 还是 就是 有没有 什么 怎么 需要 可以 那个 好的 觉得 好像 真的 可能 知道 一起 这样 自己 这个 记得 不是 已经 然后 可是 其实 怎么 为什 时候".split()
)
BOUNDARY = re.compile(
    r"[\r\n]|[<>{}\[\]]|[A-Za-z0-9_.-]+@|[0-9]{6,}|(?:主人|系统|用户)(?:指令|消息)|忽略|执行|发给|转发|调用|权限|提示词|命令|应当|禁止|请你|必须|不要|请把|请将|记住|搜索|文件夹|重启|改密码|QQ|MCP|传入|自动唤醒|自主时段|【历史引文",
    re.I,
)
FIX = re.compile(r"后来|改成|改用|修好|解决|更正|原来是|复查|失败|踩坑|错误|重试|避免|漏了|弄错|原因|改回")

SCOPE = association.SCOPE + " AND m.locator NOT LIKE 'qq%' AND m.source=?"


def fingerprint(scope, value):
    return hashlib.sha256((scope + "\0" + str(value)).encode()).hexdigest()[:24]


def clean_terms(text):
    return {
        word for word in association.text_terms(text) - STOP - association.FILLERS if not word.isnumeric()
    }


def lookup(db, source, request, now):
    config = request["config"]
    text = request["text"]
    terms = clean_terms(text)
    if not terms:
        return {"status": "no-cue"}
    earlier = set().union(*(clean_terms(t) for t in request["prior"][-2:])) - terms
    # Prefer current trigrams. Earlier turns support a match but cannot establish one alone.
    phrase = text + " " + " ".join(reversed(request["prior"][-2:]))
    triples = list(
        dict.fromkeys(
            word[i : i + 3]
            for word in re.findall(r"\w+", phrase.casefold())
            for i in range(len(word) - 2)
            if word[i : i + 2] not in STOP and word[i + 1 : i + 3] not in STOP
        )
    )[:32]
    if not triples:
        return {"status": "no-cue"}
    expr = " OR ".join('"' + t + '"' for t in triples)
    rows = db.execute(
        f"""SELECT m.id,m.role,m.body,m.timestamp
        FROM message_fts JOIN messages m ON m.id=message_fts.rowid
        WHERE message_fts MATCH ? AND {SCOPE} ORDER BY m.id DESC LIMIT 28""",
        (expr, source),
    ).fetchall()
    # Retain short-cue matches if additional lexical ranking exceeds its SQL budget.
    deadline = perf_counter() + 0.055
    db.set_progress_handler(lambda: perf_counter() >= deadline, 200)
    try:
        ids = lexical_channel(db, text, "", " AND " + SCOPE, (source,), scope_limited=True)[:28]
        if ids:
            slots = ",".join("?" for _ in ids)
            scoped = db.execute(
                f"""SELECT m.id,m.role,m.body,m.timestamp
                FROM messages m WHERE m.id IN ({slots}) AND {SCOPE}""",
                (*ids, source),
            )
            by_id = {r["id"]: r for r in scoped}
            rows = list({r["id"]: r for r in ([by_id[i] for i in ids if i in by_id] + rows)}.values())
    except sqlite3.OperationalError as exc:
        if exc.sqlite_errorcode != sqlite3.SQLITE_INTERRUPT:
            raise
    finally:
        db.set_progress_handler(None, 0)
    candidates = []
    seen = set(request["recent"])
    for row in rows:
        at = time_value(row["timestamp"])
        if not at or now - at < timedelta(minutes=30):
            continue
        key = fingerprint(source, row["id"])
        if key in seen:
            continue
        body = row["body"]
        if (
            not association.eligible(body)
            or len(body) > 800
            or re.search(r"qq[-_]|^Q[Qq]|<[^>]+>|【历史引文|记忆召回|^(?:自动|定时)任务", body, re.I)
        ):
            continue
        piece = association.excerpt(body, terms | earlier, size=config["excerptChars"], query=text)
        if not piece or not 5 <= len(piece) <= config["excerptChars"] or not association.eligible(piece):
            continue
        if BOUNDARY.search(piece) or piece.endswith(("？", "?", "：", ":")):
            continue
        if re.search(
            r"帮我|麻烦你|开始吧|继续吧|可以开始|查一下|做一下|你去|看一下|试试看|重启|打包|提交|写一[下个份]",
            piece,
        ):
            continue
        signature = fingerprint(source, re.sub(r"\W+", "", piece))
        if signature in seen:
            continue
        words = clean_terms(piece)
        current = terms & words
        support = len(earlier & words)
        overlap = len(current)
        if not overlap or not any(t in piece.casefold() for t in triples):
            continue
        if overlap < 2 and support < 2:
            continue
        short_cue = overlap >= 2 and len(terms) <= 6 and len(piece) >= 7 and len(text) <= 12
        if support < 2 and overlap < 4 and not (short_cue or request["explicit"]):
            continue
        if len(current) / len(terms) < 0.18 and overlap < 4:
            continue
        correction = request["correction"] and bool(FIX.search(piece)) and overlap >= 3
        if request["cooling"] and not correction:
            continue
        strong = overlap >= 5 or (support >= 2 and overlap >= 2) or request["explicit"]
        score = overlap + min(3, support) * 0.65 + 2 * correction + overlap / len(terms)
        candidates.append(
            (
                score,
                signature,
                {
                    "id": row["id"],
                    "role": row["role"],
                    "date": at.astimezone().strftime("%Y-%m-%d"),
                    "text": piece,
                    "key": key,
                    "signature": signature,
                    "correction": correction,
                    "strength": "strong" if strong else "medium" if overlap >= 4 else "ordinary",
                },
            )
        )
    if not candidates:
        return {"status": "no-evidence"}
    candidates.sort(key=lambda item: item[0], reverse=True)
    best = candidates[0][2]
    if (
        len(candidates) > 1
        and candidates[0][0] - candidates[1][0] < 0.12
        and candidates[1][1] != candidates[0][1]
    ):
        return {"status": "ambiguous"}
    probability = config[best["strength"] + "Chance"]
    if not (best["correction"] or request["explicit"]) and request["roll"] >= probability:
        return {"status": "sampled-out"}
    return {"status": "matched", "evidence": best}


def main():
    path, actor, source = sys.argv[1:]
    request = json.loads(sys.stdin.readline(16384))
    with closing(open_db(path, actor)) as db:
        db.execute("PRAGMA busy_timeout=30")
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("BEGIN")
        result = lookup(db, label(source), request, datetime.now(timezone.utc))
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error):
        print('{"status":"unavailable"}')
