"""文字索引：中文单字切分 + PDF/AI 正文 + PSD 图层名。"""
import os
import re

CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")

# PSD 里那些没信息量的图层名
NOISE_LAYER = re.compile(
    r"^(layer|图层|组|分组|形状|文字|矩形|椭圆|圆角矩形|路径|蒙版|智能对象|组\s*\d+"
    r"|layer\s*\d+|shape\s*\d+|text\s*\d+|group\s*\d+|椭圆\s*\d+)\s*\d*$",
    re.I,
)

MAX_TEXT_CHARS = 4_000        # 单文档文字上限（按单字分词后 token 会放大，必须压住）
MAX_CHARS_PER_PAGE = 1_200    # 单页上限
MAX_PAGES_FOR_TEXT = 8
MAX_LAYERS = 200
PSD_MAX_BYTES = 200 * 1024 * 1024
PDF_MAX_BYTES = 120 * 1024 * 1024   # 超大 PDF（多为扫描件）跳过，抽不出多少字


def segment(s: str) -> str:
    """把文本切成检索单元：中文单字、英文单词。"""
    out, buf = [], []
    for ch in s:
        if CJK.match(ch):
            if buf:
                out.append("".join(buf))
                buf = []
            out.append(ch)
        elif ch.isalnum():
            buf.append(ch.lower())
        else:
            if buf:
                out.append("".join(buf))
                buf = []
    if buf:
        out.append("".join(buf))
    return " ".join(out)


def build_match(q: str):
    """把用户查询变成 FTS5 MATCH 表达式。中文走短语（支持子串），英文走前缀。"""
    q = (q or "").strip()
    if not q:
        return None
    parts = [p for p in re.split(r"\s+", q) if p]
    if not parts:
        return None
    # 纯中文（无空格）→ 整串做一个短语，等于子串匹配
    if len(parts) == 1 and CJK.search(q):
        seg = segment(q)
        return f'"{seg}"' if seg else None
    terms = []
    for t in parts:
        seg = segment(t)
        if not seg:
            continue
        if CJK.search(t):
            terms.append(f'"{seg}"')
        else:
            terms.append(seg + "*")
    return " AND ".join(terms) if terms else None


def extract_pages_text(path: str, ext: str):
    """PDF / AI 抽正文。返回 [(page_no, text)]。"""
    import pymupdf
    out, total = [], 0
    doc = pymupdf.open(path)
    try:
        if doc.needs_pass:
            return []
        for i in range(min(doc.page_count, MAX_PAGES_FOR_TEXT)):
            try:
                t = doc.load_page(i).get_text("text") or ""
            except Exception:
                continue
            t = re.sub(r"[ \t]+", " ", t).strip()
            if len(t) < 10:
                continue
            t = t[:MAX_CHARS_PER_PAGE]
            if total + len(t) > MAX_TEXT_CHARS:
                t = t[: max(0, MAX_TEXT_CHARS - total)]
            if not t:
                break
            out.append((i, t))
            total += len(t)
            if total >= MAX_TEXT_CHARS:
                break
    finally:
        doc.close()
    return out


def extract_layer_names(path: str, size: int):
    """PSD 图层名，过滤掉 Layer 1 这类噪音。"""
    if size > PSD_MAX_BYTES:
        return []
    from psd_tools import PSDImage
    names, seen = [], set()
    psd = PSDImage.open(path)
    for layer in psd.descendants():
        name = (layer.name or "").strip()
        if len(name) < 2 or len(name) > 60:
            continue
        if NOISE_LAYER.match(name):
            continue
        low = name.lower()
        if low in seen:
            continue
        seen.add(low)
        names.append(name)
        if len(names) >= MAX_LAYERS:
            break
    return names


def extract(path: str, ext: str, size: int):
    """返回 ({pages: [(no, text)]}, [layers])，绝不抛异常。"""
    pages, layers = [], []
    try:
        if ext in (".pdf", ".ai"):
            if size > PDF_MAX_BYTES:
                return [], []
            pages = extract_pages_text(path, ext)
        elif ext in (".psd", ".psb"):
            layers = extract_layer_names(path, size)
    except Exception:
        pass
    return pages, layers


def write_doc(con, doc_id: int, pages, layers):
    """写入 FTS，并记录该文档的文字状态。"""
    try:
        for pno, text in pages:
            seg = segment(text)
            if seg:
                pid = f"{doc_id}:{pno}"
                con.execute("INSERT INTO fts_text(page_id, doc_id, seg) VALUES(?,?,?)",
                            (pid, doc_id, seg))
                excerpt = re.sub(r"\s+", " ", text)[:160]
                con.execute("INSERT OR REPLACE INTO text_excerpt(page_id, doc_id, excerpt) "
                            "VALUES(?,?,?)", (pid, doc_id, excerpt))
        for name in layers:
            seg = segment(name)
            if seg:
                con.execute("INSERT INTO fts_layer(doc_id, seg) VALUES(?,?)", (doc_id, seg))
        con.execute("UPDATE docs SET text_state=? WHERE id=?",
                    (1 if (pages or layers) else 2, doc_id))
    except Exception:
        con.execute("UPDATE docs SET text_state=3 WHERE id=?", (doc_id,))


def backfill_names(con):
    """把已有 docs 的文件名/路径灌进 fts_name（幂等）。"""
    done = con.execute("SELECT COUNT(*) FROM fts_name").fetchone()[0]
    total = con.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
    if done >= total:
        return 0
    con.execute("DELETE FROM fts_name")
    rows = con.execute("SELECT id, path FROM docs").fetchall()
    batch = []
    for doc_id, path in rows:
        name = os.path.basename(path)
        batch.append((doc_id, segment(name) + " " + segment(path)))
        if len(batch) >= 5000:
            con.executemany("INSERT INTO fts_name(doc_id, seg) VALUES(?,?)", batch)
            con.commit()
            batch = []
    if batch:
        con.executemany("INSERT INTO fts_name(doc_id, seg) VALUES(?,?)", batch)
    con.commit()
    return len(rows)
