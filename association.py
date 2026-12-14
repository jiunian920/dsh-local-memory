"""One optional, source-scoped recollection using the existing FTS and chunk indexes."""

import re
import unicodedata
from datetime import datetime, timezone

from memory import time_value

FILLERS = set(
    "上次 当时 时候 的时 那个 这个 怎么 为什么 什么 为什 一下 今天 之前 那天 我想 了什 的话 这次 后来 那次 那时 事情".split()
)

SCOPE = """m.kind='transcript' AND m.role IN ('user','assistant')
    AND lower(m.source) NOT LIKE '%qq%'
    AND length(m.body) BETWEEN 1 AND 12000
    AND instr(m.body,'[redacted]')=0"""


def clock_line(body):
    return bool(
        re.match(
            r"^\s*Time sampled while preparing turn \d+,\s*step \d+:\s*\d{4}-\d\d-\d\dT", body, re.I
        )
    )


def eligible(body):
    return (
        bool(body.strip())
        and not clock_line(body)
        and not re.search(
            r"【历史引文|qq-direct|【QQ|<system-reminder>|<tool_result>|"
            r'Time sampled while preparing turn|"\s*渠道\s*"\s*:|"消息ID"\s*:|'
            r"密码|令牌|验证码|密钥|Bearer\s|api[_-]?key|access[_-]?token|[A-Za-z]:[\\/]|https?://",
            body,
            re.I,
        )
    )


def lexical(db, query):
    triples = list(
        dict.fromkeys(
            word[i : i + 3] for word in re.findall(r"\w+", query) for i in range(len(word) - 2)
        )
    )[:32]
    if not triples:
        return [
            row[0]
            for row in db.execute(
                f"SELECT m.id FROM messages m WHERE {SCOPE} AND instr(m.body,?)>0 ORDER BY m.id DESC LIMIT 48",
                (query,),
            )
        ]
    expr = " OR ".join('"' + part + '"' for part in triples)
    return [
        row[0]
        for row in db.execute(
            f"SELECT m.id FROM message_fts JOIN messages m ON m.id=message_fts.rowid WHERE message_fts MATCH ? "
            f"AND {SCOPE} ORDER BY rank LIMIT 48",
            (expr,),
        )
    ]


def text_terms(text):
    result = set()
    for word in re.findall(
        r"[a-z0-9]+|[\u3400-\u9fff]+", unicodedata.normalize("NFKC", text).casefold()
    ):
        if word.isascii():
            if len(word) > 1:
                result.add(word)
        else:
            result.update(word[i : i + 2] for i in range(len(word) - 1))
    return result


def excerpt(text, terms, size=108, *, query=""):
    # Keep whole sentences and adjacent qualifications, or abstain.
    if len(text) <= size:
        return text
    sentences = [s for s in re.split(r"(?<=[。！？!?\n])", text) if s.strip()]
    if not sentences:
        return ""
    needle = query.strip().casefold()
    best = max(
        range(len(sentences)),
        key=lambda i: (
            bool(needle and needle in sentences[i].casefold()),
            len(terms & text_terms(sentences[i])),
        ),
    )
    start = (
        max(0, best - 1)
        if re.match(r"^(但|后来|不过|其实|并非|更正|而是|结果)", sentences[best])
        else best
    )
    end = best + 1
    if end < len(sentences) and re.match(r"^(但|后来|不过|其实|并非|更正|而是|结果)", sentences[end]):
        end += 1
    answer = "".join(sentences[start:end]).strip()
    if len(answer) < 12 and start:
        answer = sentences[start - 1].strip() + answer
    return answer if 4 <= len(answer) <= size else ""


def record(row, excerpt):
    return {key: row[key] for key in ("id", "source", "session", "timestamp", "role")} | {
        "kind": "transcript", "excerpt": excerpt
    }


def semantic_passage(body, start, snippet):
    stop = start + len(snippet)
    if len(snippet) < 12 or body[start:stop] != snippet:
        return None
    left = max(body.rfind(mark, 0, start) for mark in "。！？\n") + 1
    right = re.search(r"[。！？\n]", body[stop:])
    return body[left:stop + right.end() if right else len(body)]


def choose(db, ids, query, semantic=None):
    if not ids:
        return None
    terms = text_terms(query) - FILLERS
    slots = ",".join("?" for _ in ids)
    rows = db.execute(
        f"SELECT m.id,m.role,m.timestamp,m.body,m.session,m.source FROM messages m WHERE {SCOPE} AND m.id IN ({slots})",
        tuple(ids),
    )
    now = datetime.now(timezone.utc)
    ranked, mentions = [], []
    for row in rows:
        at = time_value(row["timestamp"])
        body = row["body"]
        if not at or (now - at).total_seconds() < 1800 or len(body.strip()) < 3 or not eligible(body):
            continue
        similarity = 0.0
        if semantic:
            similarity, start, snippet = semantic[row["id"]]
            body = semantic_passage(body, start, snippet)
            if not body:
                continue
        exact = query.casefold() in body.casefold()
        overlap = len(terms & text_terms(body))
        if not exact and overlap < 2 and similarity < 0.68:
            continue
        piece = excerpt(body, terms, query=query)
        if not piece or (exact and query.casefold() not in piece.casefold()):
            continue
        hit = record(row, piece)
        if exact:
            mentions.append((at, hit))
        score = overlap / max(1, len(terms)) + 0.35 * exact + 0.325 * max(0, similarity)
        ranked.append((score, hit))
    if len(mentions) > 1:
        if re.fullmatch(r"\w{3,10}", query):
            return dict(max(mentions, key=lambda pair: pair[0])[1], mention=True)
        return None
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    if not ranked or (len(ranked) > 1 and ranked[0][0] - ranked[1][0] < 0.035):
        return None
    return ranked[0][1]


def find(db, query, model=None):
    if not isinstance(query, str) or not (2 <= len(query.strip()) <= 160):
        raise ValueError("use a 2–160 character cue")
    query = query.strip()
    if not text_terms(query) - FILLERS:
        return None
    hit = choose(db, lexical(db, query), query)
    if hit or model is None:
        return hit
    from vectors import semantic
    matches = {
        ident: (score, start, snippet)
        for ident, score, start, snippet in semantic(db, query, " AND " + SCOPE, model, offsets=True)
    }
    return choose(db, list(matches), query, matches)


def adjacent(db, anchor, direction):
    if type(anchor) is not int or not 1 <= anchor < 2**63 or direction not in ("before", "after"):
        raise ValueError("expected a positive record ID and before or after")
    origin = db.execute(f"SELECT m.* FROM messages m WHERE m.id=? AND {SCOPE}", (anchor,)).fetchone()
    if not origin or not eligible(origin["body"]):
        return None
    at = time_value(origin["timestamp"])
    now = datetime.now(timezone.utc)
    if not at or (now - at).total_seconds() < 1800:
        return None
    op, order = ("<", "DESC") if direction == "before" else (">", "ASC")
    # Filter only after ordering. Never jump over an attempt or other non-dialogue row.
    rows = db.execute(
        f"""SELECT m.*, ({SCOPE}) AS permitted FROM messages m
            WHERE m.source=? AND m.session=?
              AND (memory_epoch(m.timestamp),m.id) {op} (?,?)
            ORDER BY memory_epoch(m.timestamp) {order},m.id {order} LIMIT 5""",
        (origin["source"], origin["session"], at.timestamp(), anchor),
    )
    for row in rows:
        if not row["permitted"]:
            return None
        if row["role"] == "user" and clock_line(row["body"]):
            continue
        when = time_value(row["timestamp"])
        if not when or (now - when).total_seconds() < 1800 or not eligible(row["body"]):
            return None
        piece = excerpt(row["body"], text_terms(origin["body"]))
        return record(row, piece) if piece else None
    return None
