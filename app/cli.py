"""命令行入口：scan / index / search / stats。"""
import argparse
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image

from . import config, db, extract
from .embed import Embedder


# ---------------------------------------------------------------- 速度档位
SPEED_PRESETS = {
    # low：几乎不影响日常使用（2 进程 + 批间停顿 + 低于正常优先级）
    "low":    {"workers": 2,  "batch": 24,  "nap": 0.35, "threads": 4, "priority": "below"},
    # normal：后台建库的默认值，机械盘上 IO 抖动最小
    "normal": {"workers": 6,  "batch": 96,  "nap": 0.0,  "threads": None, "priority": "below"},
    # high：赶时间用，会明显占用磁盘
    "high":   {"workers": 14, "batch": 192, "nap": 0.0,  "threads": None, "priority": "normal"},
}

_PRIORITY_CLASS = {"idle": 0x40, "below": 0x4000, "normal": 0x20}


def set_priority(level: str):
    """调低进程优先级；子进程通过 initializer 单独设置。"""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.SetPriorityClass.restype = wintypes.BOOL
        return bool(k32.SetPriorityClass(k32.GetCurrentProcess(),
                                         _PRIORITY_CLASS.get(level, 0x20)))
    except Exception:
        return False


# ---------------------------------------------------------------- vectors
VEC_DIM = 384
ROW_BYTES = VEC_DIM * 2          # float16


def load_vectors():
    """读取 float16 裸文件；尾部不完整的一行直接丢弃。"""
    p = config.VEC_PATH
    if not p.exists():
        return np.zeros((0, VEC_DIM), dtype=np.float32)
    n = p.stat().st_size // ROW_BYTES
    if n == 0:
        return np.zeros((0, VEC_DIM), dtype=np.float32)
    a = np.fromfile(p, dtype="<f2", count=n * VEC_DIM)
    return a.reshape(-1, VEC_DIM).astype(np.float32)


def append_vectors(rows: np.ndarray):
    """追加并立即 fsync —— 进程被杀也不会丢已提交的行。"""
    if len(rows) == 0:
        return
    config.ensure_dirs()
    with open(config.VEC_PATH, "ab") as f:
        f.write(np.ascontiguousarray(rows, dtype="<f2").tobytes())
        f.flush()
        os.fsync(f.fileno())


# ---------------------------------------------------------------- scan
def cmd_scan(args):
    config.ensure_dirs()
    con = db.connect()
    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        sys.exit(f"目录不存在: {root}")

    t0 = time.time()
    n_new = n_chg = n_same = n_seen = 0
    batch = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d.lower() not in config.EXCLUDE_DIRS]
        for fn in filenames:
            ext = os.path.splitext(fn)[1].lower()
            if ext not in config.ALL_EXTS:
                continue
            full = os.path.join(dirpath, fn)
            try:
                st = os.stat(full)
            except OSError:
                continue
            n_seen += 1
            r = db.upsert_file(con, full, ext, st.st_size, st.st_mtime)
            if r == "new":
                n_new += 1
            elif r == "changed":
                n_chg += 1
            else:
                n_same += 1
            batch += 1
            if batch >= 800:
                con.commit()
                batch = 0
                print(f"\r  已扫描 {n_seen:,}  新增 {n_new:,}  变更 {n_chg:,}", end="", flush=True)
    con.commit()
    s = db.stats(con)
    print(f"\n扫描完成 {time.time()-t0:.1f}s")
    print(f"  命中可索引文件 {n_seen:,}（新增 {n_new:,} / 变更 {n_chg:,} / 未变 {n_same:,}）")
    print(f"  待处理 {s['by_status'].get('pending', 0):,} / 已完成 {s['by_status'].get('ok', 0):,}")
    con.close()


# ---------------------------------------------------------------- index
def _extract_one(job):
    """在子进程里：取图 + 预处理成 uint8，返回轻量数组。"""
    doc_id, path, ext, size = job
    try:
        pages = extract.extract(path, ext, size)
    except extract.ExtractError as e:
        return doc_id, None, str(e)
    except Exception as e:  # noqa: BLE001
        return doc_id, None, f"{type(e).__name__}: {e}"
    out = []
    try:
        for img, pno, total in pages:
            arr = Embedder.preprocess_u8(img)
            out.append((pno, img.width, img.height, arr, total))
            img.close()
    except Exception as e:  # noqa: BLE001
        return doc_id, None, f"prep: {e}"
    return doc_id, out, None


def _iter_jobs(todo, workers, priority="normal"):
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(max_workers=workers,
                             initializer=set_priority,
                             initargs=(priority,)) as ex:
        yield from ex.map(_extract_one, todo, chunksize=4)


def cmd_index(args):
    config.ensure_dirs()
    speed = SPEED_PRESETS[args.speed]
    set_priority(speed["priority"])
    con = db.connect()
    exts = [e.strip().lower() for e in args.ext.split(",")] if args.ext else None
    todo = db.pending(con, args.limit, exts, args.match)
    if not todo:
        print("没有待处理的文件。先跑 scan。")
        return

    vec_len = len(load_vectors())
    workers = args.workers or speed["workers"]
    batch = args.batch or speed["batch"]
    emb = Embedder(threads=args.threads or speed["threads"])
    print(f"已有向量 {vec_len:,} 条；本次待处理 {len(todo):,} 个文件")
    print(f"速度档位：{args.speed}（进程 {workers} · 批 {batch} · "
          f"进程优先级 {speed['priority']}{' · 批间停顿 %.2fs' % speed['nap'] if speed['nap'] else ''}）")

    t0 = time.time()
    done = 0
    ok_pages = 0
    fails = 0
    pend_imgs, pend_meta = [], []
    base_row = vec_len

    def flush():
        nonlocal ok_pages, pend_imgs, pend_meta, base_row
        if not pend_imgs:
            return
        v = emb.encode_u8(pend_imgs)
        append_vectors(v)                      # 先持久化
        by_doc = {}
        for k, (doc_id, pno, w, h, total) in enumerate(pend_meta):
            by_doc.setdefault(doc_id, []).append((pno, w, h, base_row + k))
        base_row += len(pend_imgs)
        for doc_id, plist in by_doc.items():
            db.mark_ok(con, doc_id, plist)
            ok_pages += len(plist)
        con.commit()                           # 再提交引用
        pend_imgs, pend_meta = [], []
        if speed["nap"]:
            time.sleep(speed["nap"])

    for doc_id, pages, err in _iter_jobs(todo, workers, speed["priority"]):
        if err:
            db.mark_fail(con, doc_id, err)
            fails += 1
        else:
            for pno, w, h, arr, total in pages:
                pend_imgs.append(arr)
                pend_meta.append((doc_id, pno, w, h, total))
        done += 1
        if len(pend_imgs) >= batch:
            flush()
        if done % 200 == 0:
            el = time.time() - t0
            rate = done / max(el, 1e-6)
            eta = (len(todo) - done) / max(rate, 1e-6)
            print(f"\r  {done:,}/{len(todo):,} 文件  {ok_pages:,} 页  "
                  f"{rate:.1f} 文件/s  ETA {eta/60:.1f} min  失败 {fails}", end="", flush=True)

    flush()
    print(f"\n完成：{time.time()-t0:.0f}s，向量总数 {base_row:,}，失败 {fails}")
    con.close()

# ---------------------------------------------------------------- search
def cmd_search(args):
    con = db.connect()
    vec = load_vectors()
    if len(vec) == 0:
        sys.exit("索引为空，先跑 scan + index。")

    rows = db.search_rows(con, args.scope)
    if not rows:
        sys.exit("该范围内没有已索引的文件。")
    row_ids = np.fromiter((r[0] for r in rows), dtype=np.int64, count=len(rows))

    emb = Embedder(threads=args.threads)
    src = args.image
    img = None
    if args.clipboard:
        from PIL import ImageGrab
        cb = ImageGrab.grabclipboard()
        if cb is None:
            sys.exit("剪贴板里没有图片。先截图（Win+Shift+S）再试。")
        if isinstance(cb, list):
            src = cb[0]
            img = Image.open(src)
        else:
            img = cb
            src = "<剪贴板>"
        img.load()
    else:
        img = Image.open(src)
        img.load()
    t0 = time.perf_counter()
    q = emb.encode([img])[0]
    scores = vec[row_ids] @ q
    t1 = time.perf_counter()

    k = min(args.top, len(scores))
    idx = np.argpartition(-scores, k - 1)[:k]
    idx = idx[np.argsort(-scores[idx])]

    print(f"\n查询：{os.path.basename(str(src))}  范围：{args.scope or '全部'}  "
          f"候选 {len(rows):,}  检索 {(t1-t0)*1000:.0f} ms\n")
    for rank, i in enumerate(idx, 1):
        vr, path, ext, page, pages, w, h = rows[int(i)]
        pg = f"  P{page+1}/{pages}" if pages > 1 else ""
        print(f"{rank:2d}. {scores[int(i)]:.4f}{pg}  {path}")
    con.close()


# ---------------------------------------------------------------- stats
def cmd_stats(args):
    con = db.connect()
    s = db.stats(con)
    print("文件总数 :", f"{s['total']:,}")
    print("向量条数 :", f"{s['vectors']:,}")
    print("状态     :", ", ".join(f"{k}={v:,}" for k, v in s["by_status"].items()))
    print("格式分布 :", ", ".join(f"{k}={v:,}" for k, v in s["by_ext"].items()))
    con.close()


# ---------------------------------------------------------------- find
def cmd_find(args):
    """按路径/文件名子串查库里的记录（调试与人工核对用）。"""
    con = db.connect()
    like = f"%{args.match}%"
    rows = con.execute(
        "SELECT status, ext, path FROM docs WHERE path LIKE ? ORDER BY path LIMIT ?",
        (like, args.limit),
    ).fetchall()
    print(f"匹配 {len(rows)} 条（上限 {args.limit}）：")
    for st, ext, p in rows:
        print(f"  [{st:7s}] {ext:5s} {p}")
    con.close()


def main(argv=None):
    p = argparse.ArgumentParser(prog="图源录", description="本地素材溯源搜索")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="扫描目录，登记文件")
    s.add_argument("--root", required=True)
    s.set_defaults(func=cmd_scan)

    i = sub.add_parser("index", help="取图 + 向量化")
    i.add_argument("--limit", type=int, default=None)
    i.add_argument("--speed", choices=list(SPEED_PRESETS), default="normal",
                   help="low=几乎不占资源 / normal=默认 / high=最快")
    i.add_argument("--workers", type=int, default=None, help="覆盖档位的取图进程数")
    i.add_argument("--threads", type=int, default=None, help="覆盖 ONNX 线程数")
    i.add_argument("--batch", type=int, default=None, help="覆盖档位的批大小")
    i.add_argument("--ext", default=None, help="只处理这些扩展名，逗号分隔")
    i.add_argument("--match", default=None, help="路径 LIKE 过滤，如 %%奖学金%%")
    i.set_defaults(func=cmd_index)

    q = sub.add_parser("search", help="以图搜图")
    q.add_argument("image", nargs="?", default=None, help="查询图片路径（用 --clipboard 时可省）")
    q.add_argument("--clipboard", action="store_true", help="直接读剪贴板里的图片")
    q.add_argument("--scope", default=None, help="限定目录前缀")
    q.add_argument("--top", type=int, default=15)
    q.add_argument("--threads", type=int, default=None)
    q.set_defaults(func=cmd_search)

    st = sub.add_parser("stats", help="查看索引状态")
    st.set_defaults(func=cmd_stats)

    f = sub.add_parser("find", help="按路径子串查记录")
    f.add_argument("match")
    f.add_argument("--limit", type=int, default=40)
    f.set_defaults(func=cmd_find)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
