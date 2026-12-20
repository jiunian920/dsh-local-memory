"""Markdown source parsing and metadata shared by import and directory views."""
from datetime import date, datetime, timezone
import hashlib
import json
import re

VIEWS = ("人", "事", "约定", "日子", "素材")
EVENT_MOODS = frozenset("开心 累 怕 气 踏实 骄傲 难过 平静 心虚 期待".split())
HEADER = re.compile(r"^\s*<!--\s*memory\s*\r?\n(.*?)\r?\n\s*-->", re.S)
DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
MARKDOWN_PREFIX = re.compile(r"^[ ]{0,3}(?:[-*][ \t]+)?")
MOOD_FIELD = re.compile(r"^情绪\s*[:：]\s*")


def day(value):
    if isinstance(value, str):
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            pass
    return None


def strings(value, width=72):
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(x.strip()[:width] for x in value if isinstance(x, str) and x.strip()))[:32]


def outside_fences(text, *, numbered=False):
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        content = line[MARKDOWN_PREFIX.match(line).end():]
        fence_marker = re.match(r"^(`{3,}|~{3,})", content)
        if fence_marker:
            marker = fence_marker[1]
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence) and not content[len(marker):].strip():
                fence = None
        elif fence is None:
            yield (number, content) if numbered else (line, content)


def labels(line):
    accepting = False
    for part in re.split(r"[｜|]", line)[1:]:
        value = part.strip()
        explicit = MOOD_FIELD.match(value)
        if explicit:
            value = value[explicit.end():].strip()
            accepting = True
        names = [v.strip() for v in re.split("[，,、]", value) if v.strip() in EVENT_MOODS] if accepting else []
        if names:
            yield from names
        elif not explicit:
            accepting = False


def feeling_for_event(body, mood, query):
    """Resolve the requested feeling against one original event line at read time."""
    best = None
    for line, content in outside_fences(body, numbered=True):
        if not content.startswith('【事】'):
            continue
        # Use the original line position even if an identical example occurs in a code block.
        event = re.split("[｜|]", content[3:], maxsplit=1)[0].strip()
        if not event:
            continue
        matched = [name for name in labels(content) if name == mood]
        if not matched:
            continue
        fields = {}
        for part in re.split("[｜|]", content)[1:]:
            pair = re.split('[：:]', part, maxsplit=1)
            if len(pair)==2 and pair[1].strip():
                fields[pair[0].strip()] = pair[1].strip()
        basis = fields.get('依据', '记录者标注')
        if basis not in ('本人自述','本人确认','当事人原话','第三方转述','程序推测','记录者标注'):
            basis = '记录者标注'
        detail = {'line': line, 'labels': matched, 'aspect': fields.get('指向', event)[:100],
                  'basis': basis, 'who': fields.get('感受者', '未注明')[:40]}
        for key, field in [('原话','words'),('感受时间','at'),('编号','key'),('经历','episode')]:
            if key in fields:
                detail[field] = fields[key][:100]
        score = sum(query[i:i+2] in event or query[i:i+2] in detail['aspect']
                    for i in range(len(query)-1))
        if best is None or score > best[0]:
            best = score, content[:320], detail
    return best


def document_paths(root):
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("document source must be a directory")
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root):
            continue
        if path.suffix.lower() not in (".md", ".txt") or path.name.startswith("_") or "模板" in path.name:
            continue
        yield path


def read_documents(root, source, diary=False, event_log=False, *, file=None):
    from memory import redact

    root = root.resolve(strict=True)
    for path in document_paths(root) if file is None else [file]:
        if path.is_symlink() or not path.resolve(strict=True).is_relative_to(root):
            raise ValueError("document left the selected directory")
        text = redact(path.read_text(encoding="utf-8-sig"))
        header = HEADER.match(text)
        meta = json.loads(header[1]) if header else {}
        if not isinstance(meta, dict):
            raise ValueError("expected an object in document metadata")
        body = text[header.end():].lstrip("\r\n") if header else text
        match = DATE.search(path.name)
        at = day(meta.get("at")) or (day(match[0]) if match else None)
        topics = strings(meta.get("topics"))
        if isinstance(meta.get("topic"), str) and meta["topic"].strip():
            topics = strings([meta["topic"], *topics])
        elif diary and "diary" not in topics:
            topics.insert(0, "diary")
        moods = strings(meta.get("mood"))
        pins = []
        for line, content in outside_fences(body):
            if line.startswith("【固定】") and line[4:].strip():
                pins.append(line[4:].strip())
            if event_log and content.startswith("【事】"):
                moods.extend(labels(content))
        details = {"at": at, "topics": topics, "mood": strings(moods), "diary": bool(diary),
                   "mood_candidates": strings(meta.get("mood_candidates"))}
        if isinstance(meta.get("summary"), str):
            details["summary"] = meta["summary"].strip()[:240]
        if meta.get("status") in ("active", "withdrawn", "proposed") and day(meta.get("checked_at")):
            details.update(status=meta["status"], checked_at=day(meta["checked_at"]))
        relative = path.relative_to(root).as_posix()
        yield {"source":source,"session":relative,"locator":"document","role":"document","kind":"summary",
               "timestamp":datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(), "body":body,
               "details":details, "pin_reason":"；".join(dict.fromkeys(pins))[:500]}


def topic_settings(db):
    value = db.execute("SELECT value FROM metadata WHERE key='topics'").fetchone()
    return json.loads(value[0]) if value else [{"id":"diary","label":"日记","view":"日子","aliases":[]}]


def resolve_topic(db, text):
    for topic in topic_settings(db):
        keys = (topic["id"], topic["label"], *topic["aliases"])
        if any(text.casefold() == key.casefold() for key in keys):
            return topic["id"]
    return text


def import_topics(db, path):
    topics = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(topics, list) or any(not isinstance(topic, dict) for topic in topics):
        raise ValueError("topics must be an array of objects")
    records = []
    for topic in topics:
        ident, label, view = topic.get("id"), topic.get("label"), topic.get("view")
        if not all(isinstance(x, str) and x.strip() and len(x) <= 72 for x in (ident, label)) or view not in VIEWS:
            raise ValueError("each topic must have an ID, label and directory view")
        if any(ident == existing["id"] for existing in records):
            raise ValueError("duplicate topic ID")
        records.append({"id":ident,"label":label,"view":view,"aliases":strings(topic.get("aliases"))})
    from memory import writer
    with writer(db):
        db.execute("INSERT OR REPLACE INTO metadata VALUES ('topics',?)", (json.dumps(records,ensure_ascii=False),))
    return {"topics":len(records)}


def store_details(db, ident, details, reason):
    stored = db.execute("SELECT details FROM cards WHERE message_id=?", (ident,)).fetchone()
    old = json.loads(stored[0]) if stored else {}
    updated = {**details,"recorded_at":old.get("recorded_at") or datetime.now(timezone.utc).isoformat()}
    if updated != old:
        db.execute("UPDATE cards SET details=? WHERE message_id=?", (json.dumps(updated,ensure_ascii=False),ident))
    if reason:
        marker = hashlib.sha256(reason.encode("utf-8")).hexdigest()
        previous = db.execute("SELECT pin_marker FROM memory_policy WHERE message_id=?", (ident,)).fetchone()
        if previous is None or previous[0] != marker:
            db.execute("""INSERT INTO memory_policy(message_id,pinned,importance,pin_reason,pin_marker) VALUES(?,1,3,?,?)
                          ON CONFLICT(message_id) DO UPDATE SET pinned=1,importance=max(3,importance),
                          pin_reason=excluded.pin_reason,pin_marker=excluded.pin_marker""",(ident,reason,marker))
            from memory import append_event
            append_event(db,ident,"policy",{"pinned":True,"pin_reason":reason,"origin":"document"})


def filters(db, *, topic=None, date_from=None, date_to=None, diary=False, mood=None):
    conditions = []
    values = []
    if topic:
        conditions.append("EXISTS (SELECT 1 FROM json_each(cd.details,'$.topics') WHERE value=?)")
        values.append(resolve_topic(db, topic))
    for value, operator in ((date_from, ">="), (date_to, "<=")):
        if value is not None:
            if day(value) != value:
                raise ValueError("dates must use YYYY-MM-DD")
            conditions.append(f"json_extract(cd.details,'$.at') {operator} ?")
            values.append(value)
    if diary:
        conditions.append("json_extract(cd.details,'$.diary')=1")
    if mood:
        conditions.append("""(EXISTS (SELECT 1 FROM json_each(cd.details,'$.mood') WHERE value=?)
                            OR EXISTS (SELECT 1 FROM json_each(cd.details,'$.mood_candidates') WHERE value=?))""")
        values.extend((mood,mood))
    return ("".join(" AND "+condition for condition in conditions),tuple(values))



def directory(db, view, topic=None, limit=30):
    if view not in VIEWS:
        raise ValueError("unknown directory view")
    limit = min(max(int(limit),1),200)
    ident = resolve_topic(db,topic) if topic else None
    topics = [item for item in topic_settings(db) if item["view"]==view]
    condition = "EXISTS (SELECT 1 FROM json_each(cd.details,'$.topics') WHERE value=?)"
    for item in topics:
        last = db.execute(f"""SELECT coalesce(json_extract(cd.details,'$.recorded_at'), m.timestamp) updated
                              FROM cards cd JOIN messages m ON m.id=cd.message_id
                              WHERE {condition} ORDER BY memory_epoch(updated) DESC,m.id DESC LIMIT 1""",
                          (item["id"],)).fetchone()
        item["last_updated"] = last[0] if last else None
    output = {"view":view,"topics":topics,"records":[]}
    conditions = ["m.kind<>'attempt'"]
    params = []
    if ident:
        conditions.append(condition)
        params.append(ident)
    elif view == "约定":
        conditions.append("p.pinned=1")
    elif view == "日子":
        conditions.append("json_extract(cd.details,'$.diary')=1")
    else:
        return output
    rows = db.execute(f"""SELECT m.id,m.source,m.session,m.timestamp,m.kind, cd.extract, cd.details,
                           p.pinned,p.pin_reason FROM cards cd JOIN messages m ON m.id=cd.message_id
                           LEFT JOIN memory_policy p ON p.message_id=m.id
                           WHERE {' AND '.join(conditions)}
                           ORDER BY memory_epoch(coalesce(json_extract(cd.details,'$.at'),m.timestamp)) DESC,m.id DESC
                           LIMIT ?""",(*params,limit))
    for row in rows:
        details = json.loads(row["details"])
        output["records"].append({"id":row["id"],"source":row["source"],"session":row["session"],
                                  "timestamp":row["timestamp"],"kind":row["kind"],"at":details.get("at"),
                                  "title":details.get("summary") or row["extract"],"mood":details.get("mood",[]),
                                  "pinned":bool(row["pinned"]),"pin_reason":row["pin_reason"] or ""})
    if ident:
        state = db.execute(f"""SELECT m.id,cd.details FROM cards cd JOIN messages m ON m.id=cd.message_id
                               WHERE {condition} AND m.kind='summary'
                               AND json_extract(cd.details,'$.status') IN ('active','withdrawn')
                               ORDER BY memory_epoch(json_extract(cd.details,'$.checked_at')) DESC,m.id DESC LIMIT 1""",
                           (ident,)).fetchone()
        if state and (meta:=json.loads(state["details"]))["status"]=="active":
            output["current"]={"summary":meta.get("summary"),"checked_at":meta["checked_at"],"evidence_id":state["id"]}
    return output
