"""索引自检与修复：保证 pages.vec_row 都落在 vectors.npy 范围内。"""
import sys

import numpy as np

from . import config, db


def check(con, vec_len):
    total = con.execute("SELECT COUNT(*), MAX(vec_row) FROM pages").fetchone()
    ok_docs = con.execute("SELECT COUNT(*) FROM docs WHERE status='ok'").fetchone()[0]
    return {"pages": total[0], "max_vec_row": total[1], "ok_docs": ok_docs, "vectors": vec_len}


def repair(con, vec_len, dry=False):
    rows = con.execute("SELECT id, doc_id FROM pages WHERE vec_row >= ?", (vec_len,)).fetchall()
    if not rows:
        return 0
    if dry:
        return len(rows)
    doc_ids = sorted({r[1] for r in rows})
    con.executemany("DELETE FROM pages WHERE id=?", [(r[0],) for r in rows])
    con.executemany("UPDATE docs SET status='pending', pages=0 WHERE id=?", [(d,) for d in doc_ids])
    con.commit()
    return len(rows)


def main():
    con = db.connect()
    vec_len = 0
    if config.VEC_PATH.exists():
        vec_len = config.VEC_PATH.stat().st_size // (384 * 2)
    s = check(con, vec_len)
    print(f"向量文件 {s['vectors']:,} 条 | pages 表 {s['pages']:,} 条 | max vec_row {s['max_vec_row']} | ok 文档 {s['ok_docs']:,}")
    bad = repair(con, vec_len, dry=True)
    if bad:
        print(f"发现 {bad:,} 条越界记录", end="")
        if "--fix" in sys.argv:
            n = repair(con, vec_len)
            print(f" —— 已修复，{n:,} 条 pages 删除，相关文档重新置为 pending")
        else:
            print("（加 --fix 修复）")
        return 1
    print("一致性检查通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
