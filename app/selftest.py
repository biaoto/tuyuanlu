"""自检：抽若干已索引文件，用它们的首页反查，看能否找回自己。"""
import random
import sys

import numpy as np
from PIL import Image

from . import config, db, extract
from .embed import Embedder
from .cli import load_vectors

random.seed(11)


def main(n=12):
    con = db.connect()
    vec = load_vectors()
    rows = con.execute(
        "SELECT d.id, d.path, d.ext FROM docs d WHERE d.status='ok' ORDER BY RANDOM() LIMIT ?", (n,)
    ).fetchall()
    if not rows:
        sys.exit("没有已索引文件")
    emb = Embedder()
    hits_top1 = hits_top5 = 0
    for doc_id, path, ext in rows:
        try:
            pages = extract.extract(path, ext, 0)
        except Exception as e:  # noqa: BLE001
            print(f"  skip {path[-40:]}: {e}")
            continue
        img = pages[0][0]
        q = emb.encode([img])[0]
        scores = vec @ q
        order = np.argsort(-scores)[:5]
        self_row = con.execute("SELECT vec_row FROM pages WHERE doc_id=? ORDER BY page LIMIT 1",
                               (doc_id,)).fetchone()[0]
        pos = int(np.where(order == self_row)[0][0]) + 1 if self_row in order else 99
        hits_top1 += pos == 1
        hits_top5 += pos <= 5
        top = con.execute(
            "SELECT d.path FROM pages p JOIN docs d ON d.id=p.doc_id WHERE p.vec_row=?", (int(order[0]),)
        ).fetchone()[0]
        print(f"  {'OK ' if pos == 1 else 'MISS'} rank={pos}  {path[-52:]}")
        if pos != 1:
            print(f"        top1 -> {top[-60:]}")
    print(f"\n自检完成：Top1 {hits_top1}/{n}  Top5 {hits_top5}/{n}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 12)
