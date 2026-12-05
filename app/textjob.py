"""文字索引的后台任务：可暂停 / 继续，和建库任务独立。"""
import threading
import time
from concurrent.futures import ProcessPoolExecutor

from . import db, textindex


def _work(job):
    doc_id, path, ext, size = job
    try:
        pages, layers = textindex.extract(path, ext, size)
        return doc_id, pages, layers, None
    except Exception as e:  # noqa: BLE001
        return doc_id, None, None, f"{type(e).__name__}: {e}"


class TextJob:
    def __init__(self):
        self.thread = None
        self.state = "idle"          # idle | running | paused | done | error
        self.total = 0
        self.done = 0
        self.with_text = 0
        self.failed = 0
        self.error = None
        self.started_at = None
        self._pause = threading.Event()
        self._stop = False
        self._workers = 6

    def start(self, workers=6):
        if self.thread and self.thread.is_alive():
            return {"error": "文字索引正在跑"}
        self._workers = max(1, int(workers))
        self._pause.clear()
        self._stop = False
        self.total = self.done = self.with_text = self.failed = 0
        self.error = None
        self.state = "running"
        self.started_at = time.time()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        return {"ok": True}

    def pause(self):
        if self.state != "running":
            return {"error": "当前没有在跑"}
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
        if self.started_at and self.done:
            rate = self.done / max(time.time() - self.started_at, 1e-6)
        return {
            "state": self.state, "total": self.total, "done": self.done,
            "with_text": self.with_text, "failed": self.failed,
            "rate": round(rate, 1), "error": self.error,
        }

    def _run(self):
        con = db.connect()
        try:
            # 先把文件名灌进 FTS（幂等，第一次会花几秒）
            textindex.backfill_names(con)

            # 图片类没有文字可抽，直接标成"无文字"，避免白跑一遍进程池
            con.execute(
                "UPDATE docs SET text_state=2 WHERE status='ok' AND text_state=0 "
                "AND ext NOT IN ('.pdf','.ai','.psd','.psb')")
            con.commit()

            todo = con.execute(
                "SELECT id, path, ext, size FROM docs "
                "WHERE status='ok' AND text_state=0 "
                "ORDER BY CASE ext WHEN '.pdf' THEN 0 WHEN '.ai' THEN 1 ELSE 2 END").fetchall()
            self.total = len(todo)
            if not todo:
                self.state = "done"
                return

            from .cli import set_priority
            from concurrent.futures import as_completed
            set_priority("below")
            # 抽取放独立进程；按“谁先完成谁先入库”，避免大文件卡住整个队列
            with ProcessPoolExecutor(max_workers=self._workers,
                                     initializer=set_priority,
                                     initargs=("below",)) as ex:
                futures = [ex.submit(_work, row) for row in todo]
                for fut in as_completed(futures):
                    while self._pause.is_set() and not self._stop:
                        time.sleep(0.2)
                    if self._stop:
                        self.state = "idle"
                        return
                    try:
                        doc_id, pages, layers, err = fut.result()
                    except Exception as e:  # noqa: BLE001
                        self.failed += 1
                        self.done += 1
                        continue
                    if err is not None:
                        con.execute("UPDATE docs SET text_state=3 WHERE id=?", (doc_id,))
                        self.failed += 1
                    else:
                        textindex.write_doc(con, doc_id, pages, layers)
                        if pages or layers:
                            self.with_text += 1
                    self.done += 1
                    if self.done % 200 == 0:
                        con.commit()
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


TJOB = TextJob()
