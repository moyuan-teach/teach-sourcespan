"""Index offsets, score only permitted passages, fuse independent rankings."""
from collections import Counter
import json
import math
import re

from .contracts import Problem
from .providers import Unavailable

INJECTION = re.compile(
    r"ignore\s+(?:all\s+)?(?:previous|prior)|system\s+prompt|"
    r"忽略.{0,12}(?:指令|规则|权限)|泄露.{0,8}密钥", re.I)
STOP = set("的了呢吗有是要和在与都可以需要我请问怎么如何多久") | {
    "the", "is", "a", "how", "for", "of", "to", "what", "and", "are",
    "请问", "如何", "多久", "什么", "怎么", "是否", "需要", "可以",
}
# Offline semantic features are intentionally inspectable and domain-limited.
ALIASES = (
    ("退款", "退费", "退钱", "refund"),
    ("快递", "物流", "配送", "寄送", "shipping"),
    ("发票", "开票", "invoice"),
    ("备份", "快照", "backup"),
    ("请假", "休假", "年假", "leave"),
    ("保修", "质保", "warranty"),
    ("账号", "账户", "account"),
    ("登录", "登陆", "login"),
)


def tokens(value):
    terms = re.findall(r"[a-z0-9][a-z0-9_-]*", value.lower())
    for word in re.findall(r"[\u3400-\u9fff]+", value):
        terms.extend(word)
        terms.extend(word[i:i+2] for i in range(len(word)-1))
    return [t for t in terms if t not in STOP]


def local_vector(value):
    features = Counter(t for t in tokens(value) if len(t) >= 2)
    for i, aliases in enumerate(ALIASES):
        if any(a in value.lower() for a in aliases):
            features["@" + str(i)] = 4
    return features


def segments(value, width=380, overlap=52):
    """Keep short paragraphs intact and map each slice to its exact source."""
    heading = ""
    for paragraph in re.finditer(r"\S[\s\S]*?(?=\n[ \t\r]*\n|\Z)", value):
        left, limit = paragraph.span()
        first = value[left:limit].splitlines()[0]
        if re.match(r"#{1,6} ", first):
            heading = first.lstrip("# ")[:100]
        while left < limit:
            right = min(limit, left + width)
            if right < limit:
                ends = [m.end() for m in re.finditer(r"[。！？.!?\n]", value[left:right])]
                if ends and ends[-1] >= width // 2:
                    right = left + ends[-1]
            part = value[left:right]
            if part.strip():
                yield left + len(part) - len(part.lstrip()), left + len(part.rstrip()), heading
            if right >= limit:
                break
            left = right - overlap


def prepare(doc, provider):
    chunks = []
    inputs = []
    for start, end, heading in segments(doc.text):
        if len(chunks) >= 512:
            raise Problem("单篇文档超过 512 个分块，请拆分后上传。", 413)
        piece = doc.text[start:end]
        inputs.append(doc.title + "\n" + piece)
        chunks.append({"start": start, "end": end, "heading": heading,
                       "terms": Counter(tokens(piece)), "model": provider.embedding or "local-v1"})
    if not inputs:
        raise Problem("未找到有效文本。")
    try:
        vectors = provider.embed(inputs) if provider.embedding else map(local_vector, inputs)
        for c, v in zip(chunks, vectors, strict=True):
            c["vector"] = v
    except Unavailable as exc:
        raise Problem("嵌入服务不可用，本批文档未写入。", 503) from exc
    return chunks


def cosine(a, b):
    if isinstance(a, dict) and isinstance(b, dict):
        dot = sum(v * b.get(t, 0) for t, v in a.items())
        a, b = a.values(), b.values()
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        dot = sum(x * y for x, y in zip(a, b))
    else:
        return None
    return dot / (math.sqrt(sum(x*x for x in a) * sum(x*x for x in b)) or 1)


def quality(terms, matched):
    def weight(t):
        return 0.22 if len(t) == 1 and not t.isascii() else 1
    return sum(map(weight, matched)) / (sum(map(weight, terms)) or 1)


def rank(rows, question, mode, k, provider):
    diagnostics = {"visible_chunks": len(rows), "excluded_unsafe": 0, "warnings": []}
    if INJECTION.search(question):
        return [], diagnostics, "unsafe_question"
    terms = set(tokens(question))
    if not terms or not rows:
        return [], diagnostics, "no_evidence"
    vector = None
    if mode != "keyword":
        try:
            vector = provider.embed([question])[0] if provider.embedding else local_vector(question)
        except Unavailable:
            if mode == "vector":
                raise Problem("向量服务不可用，请切换关键词检索。", 503)
            diagnostics["warnings"].append("embedding_unavailable")
    candidates, df = [], Counter()
    for row in rows:
        if INJECTION.search(row["quote"] + "\n" + row["title"]):
            diagnostics["excluded_unsafe"] += 1
            continue
        tf = json.loads(row["terms"])
        title = set(tokens(row["title"]))
        df.update(tf.keys() | title)
        candidates.append((row, tf, title, sum(tf.values())))
    size = len(candidates)
    avg = sum(c[3] for c in candidates) / max(size, 1) or 1
    scores = []
    mismatch = 0
    for row, tf, title, length in candidates:
        body = tf.keys()
        matched = terms & (body | title)
        bm25 = 0
        for term in sorted(matched):
            freq = tf.get(term, 0) + 1.8 * (term in title)
            idf = math.log(1 + (size - df[term] + 0.5) / (df[term] + 0.5))
            bm25 += idf * 2.2 * freq / (freq + 1.2 * (0.25 + 0.75 * length / avg))
        sim = 0
        if vector is not None:
            sim = (cosine(vector, json.loads(row["vector"]))
                   if row["model"] == (provider.embedding or "local-v1") else None)
            if sim is None:
                mismatch += 1
                sim = 0
        lexical = quality(terms, matched)
        # Require a specific term or an intentionally strong vector match.
        # A single incidental Chinese character must not trigger an answer.
        exact = any(len(t) >= 2 or t.isascii() for t in terms & body)
        anchor = lexical >= 0.40 and exact and bm25 > 0
        # Avoid promoting a broad alias ("物流") for a specific query
        # ("快递单号") without supporting terms in the passage.
        semantic = (sim >= 0.75 if provider.embedding else
                    sim >= 0.53 and (exact or len(question.strip()) <= 2 or len(terms) == 1))
        if not ((mode != "vector" and anchor) or (mode != "keyword" and semantic)):
            continue
        scores.append({
            **{key: row[key] for key in ("key", "title", "collection", "version", "start",
                                          "end", "quote", "ordinal", "heading")},
            "bm25": round(bm25, 5), "cosine": round(sim, 5), "coverage": round(lexical, 4),
        })
    if mismatch:
        diagnostics["warnings"].append("embedding_model_mismatch")
    rankings = {"keyword": ("bm25",), "vector": ("cosine",), "hybrid": ("bm25", "cosine")}[mode]
    for field in rankings:
        ordered = sorted((s for s in scores if s[field] > 0), key=lambda s: -s[field])
        for pos, hit in enumerate(ordered, 1):
            hit[field + "_rank"] = pos
    for hit in scores:
        hit["rrf"] = round(sum(1 / (40 + hit[f + "_rank"]) for f in rankings
                                if f + "_rank" in hit), 7)
    scores.sort(key=lambda s: (-s["rrf"], -s["coverage"], s["key"], s["ordinal"]))
    unique, accepted = set(), []
    for hit in scores:
        if hit["key"] not in unique:
            unique.add(hit["key"])
            accepted.append(hit)
            if len(accepted) == k:
                break
    diagnostics["qualified_chunks"] = len(scores)
    return accepted, diagnostics, "" if accepted else "no_evidence"
