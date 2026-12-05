"""SQLite 元数据层：扫描入库、待处理队列、增量更新。

docs：一个文件一行；pages：一个文件的多页，各自对应一条向量。
"""
import sqlite3
import time
from pathlib import Path

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS docs (
    id       INTEGER PRIMARY KEY,
    path     TEXT NOT NULL UNIQUE,
    ext      TEXT NOT NULL,
    size     INTEGER NOT NULL,
    mtime    REAL NOT NULL,
    pages    INTEGER NOT NULL DEFAULT 0,
    w        INTEGER,
    h        INTEGER,
    status   TEXT NOT NULL DEFAULT 'pending',   -- pending|ok|fail|skip
    err      TEXT,
    scanned  REAL
);
CREATE INDEX IF NOT EXISTS idx_status ON docs(status);
CREATE INDEX IF NOT EXISTS idx_path   ON docs(path);

CREATE TABLE IF NOT EXISTS pages (
    id       INTEGER PRIMARY KEY,
    doc_id   INTEGER NOT NULL,
    page     INTEGER NOT NULL,
    w        INTEGER,
    h        INTEGER,
    vec_row  INTEGER NOT NULL,
    UNIQUE(doc_id, page)
);
CREATE INDEX IF NOT EXISTS idx_page_doc ON pages(doc_id);
CREATE INDEX IF NOT EXISTS idx_page_vec ON pages(vec_row);

CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);

-- 文字索引：中文按单字切分建短语，支持任意长度的子串搜索
CREATE VIRTUAL TABLE IF NOT EXISTS fts_name USING fts5(
    doc_id UNINDEXED, seg, tokenize="unicode61 remove_diacritics 2");
CREATE VIRTUAL TABLE IF NOT EXISTS fts_text USING fts5(
    page_id UNINDEXED, doc_id UNINDEXED, seg, tokenize="unicode61 remove_diacritics 2");
CREATE VIRTUAL TABLE IF NOT EXISTS fts_layer USING fts5(
    doc_id UNINDEXED, seg, tokenize="unicode61 remove_diacritics 2");

CREATE TABLE IF NOT EXISTS text_excerpt (
    page_id TEXT PRIMARY KEY, doc_id INTEGER NOT NULL, excerpt TEXT);
"""


def _migrate(con):
    """给老库补列。"""
    cols = {r[1] for r in con.execute("PRAGMA table_info(docs)")}
    if "text_state" not in cols:
        con.execute("ALTER TABLE docs ADD COLUMN text_state INTEGER NOT NULL DEFAULT 0")
    con.commit()


def connect(path: Path = None) -> sqlite3.Connection:
    path = Path(path or config.DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=30, check_same_thread=False)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA temp_store=MEMORY")
    con.execute("PRAGMA cache_size=-65536")
    con.executescript(SCHEMA)
    _migrate(con)
    return con


def set_meta(con, k, v):
    con.execute("INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, str(v)))


def get_meta(con, k, default=None):
    row = con.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    return row[0] if row else default


def upsert_file(con, path: str, ext: str, size: int, mtime: float):
    """返回 'new' / 'changed' / 'same'。"""
    row = con.execute("SELECT id, size, mtime, status FROM docs WHERE path=?", (path,)).fetchone()
    if row is None:
        con.execute(
            "INSERT INTO docs(path,ext,size,mtime,status,scanned) VALUES(?,?,?,?, 'pending', ?)",
            (path, ext, size, mtime, time.time()),
        )
        return "new"
    doc_id, o_size, o_mtime, status = row
    if int(o_size) == int(size) and abs(float(o_mtime) - float(mtime)) < 1e-6 and status == "ok":
        return "same"
    con.execute("DELETE FROM pages WHERE doc_id=?", (doc_id,))
    con.execute(
        "UPDATE docs SET size=?, mtime=?, status='pending', err=NULL, pages=0, scanned=? WHERE id=?",
        (size, mtime, time.time(), doc_id),
    )
    return "changed"


def pending(con, limit: int = None, exts=None, match: str = None):
    q = "SELECT id, path, ext, size FROM docs WHERE status='pending'"
    args = []
    if exts:
        q += " AND ext IN (%s)" % ",".join("?" * len(exts))
        args.extend(exts)
    if match:
        q += " AND path LIKE ?"
        args.append(match)
    q += " ORDER BY id"
    if limit:
        q += f" LIMIT {int(limit)}"
    return con.execute(q, args).fetchall()


def mark_ok(con, doc_id, pages):
    """pages: [(page_no, w, h, vec_row), ...]"""
    if not pages:
        return mark_skip(con, doc_id, "no_pages")
    for pno, w, h, row in pages:
        con.execute(
            "INSERT OR REPLACE INTO pages(doc_id,page,w,h,vec_row) VALUES(?,?,?,?,?)",
            (doc_id, pno, w, h, row),
        )
    w0, h0 = pages[0][1], pages[0][2]
    con.execute(
        "UPDATE docs SET status='ok', pages=?, w=?, h=?, err=NULL WHERE id=?",
        (len(pages), w0, h0, doc_id),
    )


def mark_fail(con, doc_id, err: str):
    con.execute("UPDATE docs SET status='fail', err=? WHERE id=?", (str(err)[:300], doc_id))


def mark_skip(con, doc_id, why: str):
    con.execute("UPDATE docs SET status='skip', err=? WHERE id=?", (str(why)[:300], doc_id))


def stats(con):
    out = {"total": 0, "by_status": {}, "by_ext": {}}
    for st, n in con.execute("SELECT status, COUNT(*) FROM docs GROUP BY status"):
        out["by_status"][st] = n
        out["total"] += n
    for ext, n in con.execute("SELECT ext, COUNT(*) FROM docs GROUP BY ext ORDER BY COUNT(*) DESC LIMIT 12"):
        out["by_ext"][ext] = n
    out["vectors"] = con.execute("SELECT COUNT(*) FROM pages").fetchone()[0]
    return out


def search_rows(con, scope: str = None):
    """返回 [(vec_row, path, ext, page, pages, w, h)]"""
    sql = ("SELECT p.vec_row, d.path, d.ext, p.page, d.pages, p.w, p.h "
           "FROM pages p JOIN docs d ON d.id = p.doc_id")
    args = ()
    if scope:
        sql += " WHERE d.path LIKE ? ESCAPE '\\'"
        args = (_like_escape(scope) + "%",)
    return con.execute(sql, args).fetchall()


def _like_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
