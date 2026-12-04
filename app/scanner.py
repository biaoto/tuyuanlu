"""可暂停 / 继续的后台建库任务。"""
import fnmatch
import os
import threading
import time

from . import config, db
from .cli import SPEED_PRESETS, _iter_jobs, append_vectors, set_priority
from .embed import Embedder


def _match(name: str, rules) -> bool:
    low = name.lower()
    for r in rules:
        r = str(r).strip()
        if not r:
            continue
        if fnmatch.fnmatch(low, r.lower()):
            return True
    return False


def walk_roots(roots, excludes, on_file=None, on_root_done=None):
    """遍历索引根，把文件登记进库（跳过被排除的目录/文件）。"""
    n = 0
    for root in roots:
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not _match(d, excludes)]
            for fn in filenames:
                ext = os.path.splitext(fn)[1].lower()
                if ext not in config.ALL_EXTS:
                    continue
                if _match(fn, excludes):
                    continue
                full = os.path.join(dirpath, fn)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                if on_file:
                    on_file(full, ext, st)
                n += 1
        if on_root_done:
            on_root_done(root)
    return n


class IndexJob:
    def __init__(self):
        self.thread = None
        self.state = "idle"          # idle | running | paused | done | error
        self.total = 0
        self.done = 0
        self.pages = 0
        self.failed = 0
        self.speed = "normal"
        self.error = None
        self.started_at = None
        self._pause = threading.Event()
        self._stop = False

    # ---------- 控制 ----------
    def start(self, speed="normal", limit=None, roots=None, excludes=None,
              limit_mbps=0, root=None):
        if self.thread and self.thread.is_alive():
            return {"error": "已有扫描任务在跑"}
        self.speed = speed if speed in SPEED_PRESETS else "normal"
        # 指定单个路径时，扫描与建库都只针对它
        self._only_root = os.path.normpath(root) if root else None
        self._roots = [self._only_root] if self._only_root else (roots or [])
        self._excludes = excludes or []
        self._limit_mbps = float(limit_mbps or 0)
        self._pause.clear()
        self._stop = False
        self.done = self.pages = self.failed = 0
        self.total = 0
        self.scanned = 0
        self.phase = "scan"
        self.error = None
        self.state = "running"
        self.started_at = time.time()
        self.thread = threading.Thread(target=self._run, args=(limit,), daemon=True)
        self.thread.start()
        return {"ok": True}

    def pause(self):
        if self.state != "running":
            return {"error": "当前没有在跑的扫描"}
        self._pause.set()
        self.state = "paused"
        return {"ok": True}

    def resume(self):
        if self.state != "paused":
            return {"error": "当前不是暂停状态"}
        self._pause.clear()
        self.state = "running"
        return {"ok": True}

    def stop(self):
        self._stop = True
        self._pause.clear()
        if self.state in ("running", "paused"):
            self.state = "idle"
        return {"ok": True}

    def status(self):
        rate = 0.0
        if self.started_at and self.done > 0:
            rate = self.done / max(time.time() - self.started_at, 1e-6)
        return {
            "state": self.state,
            "phase": getattr(self, "phase", "index"),
            "root": getattr(self, "_only_root", None),
            "scanned": getattr(self, "scanned", 0),
            "total": self.total,
            "done": self.done,
            "pages": self.pages,
            "failed": self.failed,
            "rate": round(rate, 1),
            "speed": self.speed,
            "error": self.error,
        }

    # ---------- 工作线程 ----------
    def _run(self, limit=None):
        conf = SPEED_PRESETS[self.speed]
        set_priority(conf["priority"])
        con = db.connect()
        try:
            # 第一阶段：遍历目录，登记新文件/变更文件（排除规则在这一步生效）
            self.phase = "scan"
            if self._roots:
                def on_file(full, ext, st):
                    db.upsert_file(con, full, ext, st.st_size, st.st_mtime)
                    self.scanned += 1
                    if self.scanned % 2000 == 0:
                        con.commit()

                def on_root_done(root):
                    db.set_meta(con, f"scan:{root}", time.time())
                    con.commit()

                walk_roots(self._roots, self._excludes, on_file, on_root_done)
                con.commit()

            # 第二阶段：取图 + 向量化
            self.phase = "index"
            match = (self._only_root + "%") if self._only_root else None
            todo = db.pending(con, limit, match=match)
            self.total = len(todo)
            if not todo:
                self.state = "done"
                return
            emb = Embedder(threads=conf["threads"])
            base_row = self._vec_len()
            batch_imgs, batch_meta = [], []
            task_t0 = time.time()
            task_bytes = 0
            target_bps = self._limit_mbps * 1e6 if self._limit_mbps > 0 else 0
            sizes = {d[0]: d[3] for d in todo}

            def flush():
                nonlocal base_row, batch_imgs, batch_meta, task_bytes, task_t0
                if not batch_imgs:
                    return
                v = emb.encode_u8(batch_imgs)
                append_vectors(v)
                by_doc = {}
                for k, (doc_id, pno, w, h) in enumerate(batch_meta):
                    by_doc.setdefault(doc_id, []).append((pno, w, h, base_row + k))
                base_row += len(batch_imgs)
                for doc_id, plist in by_doc.items():
                    db.mark_ok(con, doc_id, plist)
                    self.pages += len(plist)
                con.commit()
                batch_imgs, batch_meta = [], []
                if conf["nap"]:
                    time.sleep(conf["nap"])
                # 粗粒度限速：让"已处理字节 / 已用时间"不超过设定带宽
                if target_bps:
                    expect = task_bytes / target_bps
                    actual = time.time() - task_t0
                    if expect > actual:
                        time.sleep(min(expect - actual, 5.0))

            for doc_id, pages, err in _iter_jobs(todo, conf["workers"], conf["priority"]):
                while self._pause.is_set() and not self._stop:
                    time.sleep(0.2)
                if self._stop:
                    self.state = "idle"
                    return
                if err:
                    db.mark_fail(con, doc_id, err)
                    self.failed += 1
                else:
                    for pno, w, h, arr, total in pages:
                        batch_imgs.append(arr)
                        batch_meta.append((doc_id, pno, w, h))
                self.done += 1
                task_bytes += int(sizes.get(doc_id, 0) or 0)
                if len(batch_imgs) >= conf["batch"]:
                    flush()
                if self._stop:
                    self.state = "idle"
                    return
            flush()
            con.commit()
            self.state = "done"
        except Exception as e:  # noqa: BLE001
            self.error = f"{type(e).__name__}: {e}"
            self.state = "error"
        finally:
            try:
                con.close()
            except Exception:
                pass

    @staticmethod
    def _vec_len() -> int:
        if config.VEC_PATH.exists():
            return config.VEC_PATH.stat().st_size // (384 * 2)
        return 0


JOB = IndexJob()
