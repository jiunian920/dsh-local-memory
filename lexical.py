"""Scope-aware lexical retrieval shared by CLI, MCP and desktop recall."""

import math
import re
import unicodedata
from functools import lru_cache
from heapq import nsmallest
from itertools import islice

LEXICAL_LIMIT = 80
OR_TRIGGER = 5  # 精确短语（含 LIKE 兜底）已经凑够这么多条，就不放宽
OR_POOL = 150  # 仅全集检索使用 BM25 截断
OR_CAP = 10  # 最多补进多少条
OVERLAP_MIN = 0.2  # 三字候选需要覆盖的最低加权比例
ASK_WEIGHT = 0.1  # 问法本身（是什么/叫什么名字/哪个版本）算重叠时只算一成：答话里通常不会复述问法
FRAME_WEIGHT = 0.2  # 降低称谓和时间提示在相关度评分中的占比
MAX_DF_RATIO = 0.03  # 太常见的三字组（超过有效范围的 3%）不进 OR 表达式
MAX_DF = 200  # 但小库里按占比算会把所有词都挡掉：不超过这么多条的照进
MAX_TERMS = 48  # OR 表达式最多放多少个三字组（问句很长时只留最稀有的）
PERSON_KEEP_MIN = 4  # 组含人称时，剔除人称与功能字后的剩余实词核下限（字）
POINT_CAP = 100000  # 纯中文线索组的可见记录上限
BIGRAM_POOL = 30  # 二字对象补候选时，每词最多取多少条

# 问法的标记
_ASK = re.compile(
    r"什么时候|什么名字|是什么|为什么|为何|怎么样|怎样|怎么|在哪里|在哪|哪一天|哪一位|哪个|哪里|哪天|哪一|哪|几号|几月|几点|几|多少|多长|多久|多大|多高|多远|多重|如何|是谁|谁|有没有|是否|是不是|能否|能不能|可不可以|吗|呢|咋|什么|\b(?:where|when|what|who|how|why|which|whose)\b",
    re.I,
)

# 句首称谓和叙事时间提示。
_FRAME = re.compile(
    r"^(?:主人|人家|我们|你们|她们|他们|它们|你|您|她|他|它|咱)|第一次|头一次|头一回|上一次|上次|这次|那次|那回|那一次|有一次|有一天|那天|当时|后来|之后|以前|之前|原来|刚才|刚刚|最近|今天|明天|昨天|前天|小时候|童年|幼时|小的时候|去年|前年|前些天|前几日"
)

# 含人称的片段需要额外的具体对象线索。
_PERSON = re.compile(r"人家|主人|大家|你们|我们|她们|他们|[我你他她它谁咱]")
_FUNCCH = "了吗呢么是在有个这那就也都并被让给对把跟很还"
_SKIP_INITIAL = "会能可要想该得只再还把被让给跟对就都很它此这那"
# 剔除人称/指代/框架字面与功能单字后，剩下的"实词核"是判断一组是不是对象的关键
_STRIP = re.compile(
    r'人家|主人|大家|你们|我们|她们|他们|[我你他她它谁咱]|那个|这个|它|此|小时候|童年|幼时|小的时候|去年|前年|前些天|前几日|第一次|头一次|头一回|上一次|上次|这次|那次|那回|那一次|有一次|有一天|那天|当时|后来|之后|以前|之前|原来|刚才|刚刚|最近|今天|明天|昨天|前天|[了吗呢么是在有个这那就也都并被让给对把跟很还]|几月|几号|几岁|[，。、：；！？…\-—（）()""'
    ",:的]"
)

_DEICTIC = re.compile(r"那个|这个|它|此")


def _fold(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _esc_like(text):
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _shares(folded):
    # 问句里每一段"不算话题"的范围：[起点, 终点, 份额]
    spans = [[m.start(), m.end(), FRAME_WEIGHT] for m in _FRAME.finditer(folded)]
    for m in _ASK.finditer(folded):
        end = m.end()
        if folded[m.start() : m.end()].startswith(("什么", "哪", "多少", "几")):
            end = min(len(folded), end + 2)  # 问法后面那两三个字（哪个版本/什么名字）是在说答案长什么样
        spans.append([m.start(), end, ASK_WEIGHT])
    return spans


def _phrase(term):
    return '"' + term.replace('"', '""') + '"'


def _terms(c, views, join, predicate, params):
    # 词频、分母和候选始终使用同一可见集。零频片段也参与覆盖率分母。
    total = c.execute("SELECT count(*) FROM messages m" + join + " WHERE 1=1" + predicate, params).fetchone()[
        0
    ]
    sql = (
        "SELECT count(*) FROM message_fts JOIN messages m ON m.id=message_fts.rowid"
        + join
        + " WHERE message_fts MATCH ?"
        + predicate
    )
    info = {}
    for text, spans in views:
        for i in range(len(text) - 2):
            term = text[i : i + 3]
            share = min((w for start, end, w in spans if i < end and start < i + 3), default=1.0)
            if term in info:
                info[term][1] = min(info[term][1], share)
            else:
                df = c.execute(sql, (_phrase(term), *params)).fetchone()[0]
                info[term] = [math.log(1 + total / max(1, df)), share, df]
    return info, total


def _entities(c, views, join, predicate, params, info, total):
    # 相邻的主体起点合成一组，保留最后一个三字窗口的尾部。
    seen = set()
    for text, spans in views:
        i = 0
        while i < len(text) - 2:
            start = i
            while i < len(text) - 2 and not any(s <= i < e for s, e, _ in spans):
                i += 1
            if start == i:
                i += 1
                continue
            group = text[start : i + 2]
            key = group.replace(" ", "")
            if key in seen:
                continue
            seen.add(key)
            if re.search(r"[A-Za-z0-9]", group):
                yield group
                continue
            # 指代词后必须紧跟可见的稀有主体线索。
            if ref := _DEICTIC.search(group):
                pos = start + ref.end()
                tail = info.get(text[pos : pos + 3])
                if tail and tail[1] == 1 and 0 < tail[2] <= max(MAX_DF_RATIO * total, MAX_DF):
                    yield group
                continue
            if all(ch in _FUNCCH for ch in group[2:]):
                continue
            if _PERSON.search(group) and len(_STRIP.sub("", group)) < PERSON_KEEP_MIN:
                continue
            # 记录总数或各项频次之和足以证明未超限时，省掉并集查询。
            if total > POINT_CAP:
                tri = [text[j : j + 3] for j in range(start, i)]
                if sum(info[t][2] for t in tri) > POINT_CAP:
                    expr = " OR ".join(map(_phrase, tri))
                    sql = (
                        "SELECT 1 FROM message_fts JOIN messages m ON m.id=message_fts.rowid"
                        + join
                        + " WHERE message_fts MATCH ?"
                        + predicate
                        + " LIMIT 1 OFFSET ?"
                    )
                    if c.execute(sql, (expr, *params, POINT_CAP)).fetchone():
                        continue
            yield group


def _entity_probe(groups):
    words = {}
    for group in groups:
        text = group.replace(" ", "")
        for i in range(len(text) - 1):
            bg = text[i : i + 2]
            if bg[-1] not in _FUNCCH and bg[0] not in _SKIP_INITIAL:
                words[bg] = None
    return list(words)


def _scoped_phrase(c, query, phrase, join, predicate, params):
    # 单个短语的 IDF 对所有命中相同。只需比较词频和长度归一化项。
    # 用同一读快照，过滤后再截断。FTS5 trigram 的长度单位是连续三字符窗口。
    sql = (
        "SELECT m.id,m.body FROM message_fts JOIN messages m ON m.id=message_fts.rowid"
        + join
        + " WHERE message_fts MATCH ?"
        + predicate
    )
    # 纯汉字等无大小写差异的查询直接用字符串查找，也统计重叠短语。
    pattern = (
        None if query.lower() == query.upper() else re.compile("(?=" + re.escape(query) + ")", re.IGNORECASE)
    )
    rows = []
    for ident, body in c.execute(sql, (phrase, *params)):
        if pattern is None:
            freq = 0
            pos = body.find(query)
            while pos >= 0:
                freq += 1
                pos = body.find(query, pos + 1)
        else:
            freq = sum(1 for _ in pattern.finditer(body))
        rows.append((ident, max(1, freq), max(1, len(body) - 2)))
    if len(rows) < 2:
        return [r[0] for r in rows]
    if all(r[1] == rows[0][1] for r in rows):
        rows.sort(key=lambda r: (r[2], r[0]))
    else:
        # 仅在词频不同时需要可见集合的平均长度，未读取范围外正文参与计算。
        avg = (
            c.execute(
                "SELECT avg(max(0,length(m.body)-2)) FROM messages m" + join + " WHERE 1=1" + predicate,
                tuple(params),
            ).fetchone()[0]
            or 1
        )

        def rank(row):
            ident, tf, size = row
            return (-tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * size / avg)), ident)

        rows.sort(key=rank)
    return [r[0] for r in rows[:LEXICAL_LIMIT]]


def _attribute_terms(query):
    # 短属性问句要求左侧被询问对象有字面证据。仅靠右侧的属性名不足以扩展。
    match = re.fullmatch(r"(.+?)(?:是什么|是哪种|是哪个|是哪款)[^，。？！,!?]{0,5}[？?]?", query)
    if not match:
        return ()
    noun = match[1].rstrip("的").rsplit("的", 1)[-1].strip()
    if not noun:
        return ()
    tokens = re.findall(r"[a-z0-9]+(?:[._-][a-z0-9]+)*|[\u3400-\u9fff]+", noun)
    return tuple(
        dict.fromkeys(
            t
            for token in tokens
            for t in ([token] if token.isascii() else [token[i : i + 2] for i in range(len(token) - 1)])
            if len(t) >= 2
        )
    )


def _like(c, term, join, predicate, params, limit):
    sql = (
        "SELECT m.id,m.body FROM messages m"
        + join
        + " WHERE m.body LIKE ? ESCAPE '\\'"
        + predicate
        + " ORDER BY m.id DESC LIMIT ?"
    )
    return c.execute(sql, ("%" + _esc_like(term) + "%", *params, limit))


def _weights(text, info):
    # 保留重复窗口和原有浮点累加顺序，每个视角只算一次分母。
    pairs = []
    total = 0.0
    for i in range(len(text) - 2):
        term = text[i : i + 3]
        weight, share, _ = info[term]
        pairs.append((term, weight * share))
        total += weight * share
    return pairs, total


def _overlap(body, weights):
    pairs, total = weights
    hit = 0.0
    for term, weight in pairs:
        if term in body:
            hit += weight
    return hit / total if total else 0.0


def _scores(rows, excluded, required, core, weights):
    # 换行一定折成空格。在本次迭代内复用短行，拼回完整正文再做跨行匹配。
    cached = lru_cache(maxsize=2048)(_fold)

    # 同次查询内相同正文共享计算，消息编号仍逐条排序。长文绕过缓存。
    @lru_cache(maxsize=512)
    def score_of(raw):
        parts = (cached(s) if len(s) <= 1024 else _fold(s) for s in raw.split("\n"))
        body = " ".join(filter(None, parts))
        if required and not any(t in body for t in required):
            return 0.0
        if not any(t in body for t in core):
            return 0.0
        score = _overlap(body, weights[0])
        if len(weights) > 1:
            score = max(score, _overlap(body.replace(" ", ""), weights[1]))
        return score

    for ident, raw in rows:
        if ident in excluded:
            continue
        score = score_of(raw) if len(raw) <= 4096 else score_of.__wrapped__(raw)
        if score >= OVERLAP_MIN:
            yield -score, ident


def _exact(c, query, join, predicate, params, scope_limited):
    if len(query) >= 3:
        phrase = _phrase(query)
        if scope_limited:
            ids = _scoped_phrase(c, query, phrase, join, predicate, params)
        else:
            sql = (
                "SELECT m.id FROM message_fts JOIN messages m ON m.id=message_fts.rowid"
                + join
                + " WHERE message_fts MATCH ?"
                + predicate
                + " ORDER BY rank LIMIT ?"
            )
            ids = [r[0] for r in c.execute(sql, (phrase, *params, LEXICAL_LIMIT))]
        if ids:
            return ids
    return [r[0] for r in _like(c, query, join, predicate, params, LEXICAL_LIMIT)]


def lexical_channel(c, query, join, predicate, params, *, scope_limited):
    ids = _exact(c, query, join, predicate, params, scope_limited)
    if len(query) < 3 or len(ids) >= OR_TRIGGER:
        return ids

    folded = _fold(query)
    views = [(s, _shares(s)) for s in dict.fromkeys((folded, folded.replace(" ", "")))]
    info, total = _terms(c, views, join, predicate, params)
    groups = list(_entities(c, views, join, predicate, params, info, total))
    if not groups:
        return ids
    core = sorted({g[i : i + 3] for g in groups for i in range(len(g) - 2)})
    required = _attribute_terms(folded)
    ceiling = max(MAX_DF_RATIO * total, MAX_DF)
    terms = sorted((t for t, (_, _, df) in info.items() if 0 < df <= ceiling), key=lambda t: -info[t][0])[
        :MAX_TERMS
    ]
    if len(terms) < 2:
        # 二字补召没有覆盖率门槛，按原词序和倒序 ID 取满即止。
        words = _entity_probe(groups)
        core.extend(words)
        target = len(ids) + OR_CAP
        for word in words:
            for ident, raw in _like(c, word, join, predicate, params, BIGRAM_POOL):
                if ident in ids:
                    continue
                body = _fold(raw)
                if required and not any(t in body for t in required):
                    continue
                if any(t in body for t in core):
                    ids.append(ident)
                    if len(ids) == target:
                        return ids
        return ids

    expr = " OR ".join(map(_phrase, terms))
    sql = (
        "SELECT m.id,m.body FROM message_fts JOIN messages m ON m.id=message_fts.rowid"
        + join
        + " WHERE message_fts MATCH ?"
        + predicate
    )
    weights = [_weights(s, info) for s, _ in views]
    if scope_limited:
        # 先在可见范围全部打分，再按覆盖率和 ID 取前十。共享 rank 不参与。
        rows = c.execute(sql, (expr, *params))
        best = nsmallest(OR_CAP, _scores(rows, set(ids), required, core, weights))
    else:
        rows = c.execute(sql + " ORDER BY rank LIMIT ?", (expr, *params, OR_POOL))
        best = islice(_scores(rows, set(ids), required, core, weights), OR_CAP)
    return ids + [ident for _, ident in best]
