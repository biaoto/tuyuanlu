"""前端可调用的 API 层（pywebview js_api）。"""
import base64
import hashlib
import io
import json
import os
import re
import subprocess
import sys

import numpy as np
from PIL import Image

from . import config, db, extract, textindex
from .embed import Embedder
from .cli import load_vectors
from .scanner import JOB
from .textjob import TJOB

APP_NAME = "图源录"
SETTINGS = config.DATA / "settings.json"

DEFAULT_SETTINGS = {
    "roots": [],                  # 首次启动为空，由用户在界面里添加
    "close_mode": "ask",          # ask | tray | quit
    "scope": "all",
    "limit_mbps": 50,
    "interval_min": 15,
    "idle_index": True,
    "exclude": ["node_modules", "$Recycle.Bin", "WinSxS", "*.tmp"],
    "autostart": False,
    "ui_scale": 100,
}

SETTING_KEYS = {"close_mode", "limit_mbps", "interval_min", "idle_index",
                "exclude", "autostart", "ui_scale"}

FMT_MAP = {
    "图片": [".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp", ".heic", ".gif"],
    "PDF": [".pdf"],
    "AI": [".ai"],
    "PSD": [".psd", ".psb"],
}

_vec_cache = {"len": -1, "arr": None}
_emb = None


def _emb_get():
    global _emb
    if _emb is None:
        _emb = Embedder()
    return _emb


def _vectors():
    n = config.VEC_PATH.stat().st_size // (384 * 2) if config.VEC_PATH.exists() else 0
    if _vec_cache["len"] != n:
        _vec_cache["arr"] = load_vectors()
        _vec_cache["len"] = n
    return _vec_cache["arr"]


def load_settings() -> dict:
    s = dict(DEFAULT_SETTINGS)
    if SETTINGS.exists():
        try:
            s.update(json.loads(SETTINGS.read_text(encoding="utf-8")))
        except Exception:
            pass
    return s


def save_settings(s: dict):
    config.ensure_dirs()
    SETTINGS.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")


def _thumb_cache_path(path: str, page: int) -> str:
    h = hashlib.sha1(f"{path}|{page}".encode("utf-8", "ignore")).hexdigest()[:20]
    return str(config.THUMB_DIR / f"{h}.jpg")


def _to_data_url(img: Image.Image, max_w=520, quality=72) -> str:
    if img.width > max_w:
        h = round(img.height * max_w / img.width)
        img = img.resize((max_w, h), Image.LANCZOS)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def make_thumb(path: str, page: int = 0) -> str:
    """带磁盘缓存的缩略图，返回 data URL。"""
    cp = _thumb_cache_path(path, page)
    if os.path.exists(cp):
        with open(cp, "rb") as f:
            return "data:image/jpeg;base64," + base64.b64encode(f.read()).decode()
    ext = os.path.splitext(path)[1].lower()
    size = os.path.getsize(path) if os.path.exists(path) else 0
    pages = extract.extract(path, ext, size)
    img = pages[min(page, len(pages) - 1)][0]
    url = _to_data_url(img)
    img.save(cp, "JPEG", quality=72)
    return url


_disk_cache = {}


def _query_disk(drive: str) -> dict:
    """查某个盘符所在的物理盘类型（SSD / HDD / 未知）。"""
    letter = drive.rstrip(":").rstrip("\\")
    try:
        ps = (
            f"$p = Get-Partition -DriveLetter {letter} -ErrorAction Stop;"
            "$pd = Get-PhysicalDisk | Where-Object { $_.DeviceId -eq \"$($p.DiskNumber)\" };"
            "if (-not $pd) { $pd = Get-PhysicalDisk | Select-Object -First 1 };"
            "Write-Output ($pd.MediaType.ToString() + '|' + $pd.FriendlyName + '|' + $pd.BusType)"
        )
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                           capture_output=True, timeout=20, text=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out = (r.stdout or "").strip().splitlines()
        parts = out[-1].split("|") if out else []
        media = (parts[0] or "").strip() if parts else ""
        model = (parts[1] or "").strip() if len(parts) > 1 else ""
        bus = (parts[2] or "").strip() if len(parts) > 2 else ""

        if media.upper() == "SSD":
            kind = "ssd"
        elif media.upper() == "HDD":
            kind = "hdd"
        elif bus.upper() == "NVME" or "SSD" in model.upper():
            kind = "ssd"
        elif bus.upper() in ("SATA", "USB"):
            kind = "hdd"
        else:
            kind = "unknown"
        return {"drive": drive, "media": kind, "model": model, "bus": bus}
    except Exception:
        return {"drive": drive, "media": "unknown", "model": "", "bus": ""}


class Api:
    def __init__(self):
        self.settings = load_settings()
        self.window = None
        self.tray = None
        self._closing = False
        import threading
        self._quit = threading.Event()

    # ---------------- 基础状态 ----------------
    def state(self):
        con = db.connect()
        s = db.stats(con)
        con_text_docs = con.execute(
            "SELECT COUNT(*) FROM docs WHERE status='ok' AND text_state!=0").fetchone()[0]
        roots = []
        for r in self.settings["roots"]:
            n, total_bytes = con.execute(
                "SELECT COUNT(*), COALESCE(SUM(size),0) FROM docs WHERE path LIKE ?",
                (r + "%",)).fetchone()
            okn = con.execute("SELECT COUNT(*) FROM docs WHERE status='ok' AND path LIKE ?", (r + "%",)).fetchone()[0]
            txt = con.execute(
                "SELECT COUNT(*) FROM docs WHERE status='ok' AND text_state!=0 AND path LIKE ?",
                (r + "%",)).fetchone()[0]
            drive = os.path.splitdrive(r)[0] or r[:2]
            if drive not in _disk_cache:
                _disk_cache[drive] = _query_disk(drive)
            last = db.get_meta(con, f"scan:{r}")
            roots.append({"path": r, "label": r, "files": n, "indexed": okn,
                          "text_indexed": txt,
                          "bytes": int(total_bytes or 0),
                          "disk": _disk_cache[drive],
                          "last_scan": float(last) if last else None})
        con.close()
        return {
            "roots": roots,
            "total": s["total"],
            "ok": s["by_status"].get("ok", 0),
            "pending": s["by_status"].get("pending", 0),
            "fail": s["by_status"].get("fail", 0),
            "vectors": s["vectors"],
            "db_mb": round(config.DB_PATH.stat().st_size / 1e6, 1) if config.DB_PATH.exists() else 0,
            "vec_mb": round(config.VEC_PATH.stat().st_size / 1e6, 1) if config.VEC_PATH.exists() else 0,
            "close_mode": self.settings["close_mode"],
            "version": "0.1.0",
            "settings": self.settings,
            "index_job": JOB.status(),
            "text_job": TJOB.status(),
            "text_docs": con_text_docs,
            "index_dir": str(config.INDEX_DIR),
        }

    # ---------------- 索引存储 ----------------
    def index_storage(self):
        def size_of(p):
            try:
                return p.stat().st_size
            except OSError:
                return 0
        thumbs = 0
        if config.THUMB_DIR.exists():
            thumbs = sum(f.stat().st_size for f in config.THUMB_DIR.glob("*.jpg"))
        return {
            "index_dir": str(config.INDEX_DIR),
            "default_dir": str(config.DATA),
            "db_mb": round(size_of(config.DB_PATH) / 1e6, 1),
            "vec_mb": round(size_of(config.VEC_PATH) / 1e6, 1),
            "thumb_mb": round(thumbs / 1e6, 1),
            "total_mb": round((size_of(config.DB_PATH) + size_of(config.VEC_PATH) + thumbs) / 1e6, 1),
        }

    def change_index_dir(self, path, migrate=True):
        """把索引文件搬到新目录（或只切换路径）。"""
        import shutil
        from pathlib import Path

        if JOB.state in ("running", "paused"):
            return {"error": "扫描进行中，请先暂停或停止"}
        if not path or not str(path).strip():
            return {"error": "请填写目标目录"}
        target = Path(os.path.expandvars(str(path).strip())).resolve()
        if target == config.INDEX_DIR:
            return {"error": "已经在当前目录"}
        try:
            target.mkdir(parents=True, exist_ok=True)
        except Exception as e:  # noqa: BLE001
            return {"error": f"无法创建目录：{e}"}

        src = config.INDEX_DIR
        moved = 0
        if migrate:
            try:
                for name in ("index.db", "index.db-wal", "index.db-shm", "vectors.f16"):
                    s = src / name
                    if s.exists():
                        shutil.copy2(s, target / name)
                        moved += s.stat().st_size
                if config.THUMB_DIR.exists():
                    dst_thumbs = target / "thumbs"
                    dst_thumbs.mkdir(exist_ok=True)
                    for f in config.THUMB_DIR.glob("*.jpg"):
                        shutil.copy2(f, dst_thumbs / f.name)
                        moved += f.stat().st_size
            except Exception as e:  # noqa: BLE001
                return {"error": f"复制失败：{e}"}

        try:
            config.set_index_dir(target)
        except Exception as e:  # noqa: BLE001
            return {"error": f"切换失败：{e}"}

        _vec_cache["len"] = -1
        _vec_cache["arr"] = None
        return {"ok": True, "index_dir": str(config.INDEX_DIR),
                "copied_mb": round(moved / 1e6, 1), "migrated": bool(migrate)}

    # ---------------- 扫描任务 ----------------
    def index_start(self, speed="normal", limit=None, root=None):
        return JOB.start(speed, limit,
                         roots=self.settings.get("roots") or [],
                         excludes=self.settings.get("exclude") or [],
                         limit_mbps=self.settings.get("limit_mbps") or 0,
                         root=root)

    def index_pause(self):
        return JOB.pause()

    def index_resume(self):
        return JOB.resume()

    def index_stop(self):
        return JOB.stop()

    def index_status(self):
        st = JOB.status()
        con = db.connect()
        s = db.stats(con)
        con.close()
        st["pending"] = s["by_status"].get("pending", 0)
        st["ok"] = s["by_status"].get("ok", 0)
        return st

    # ---------------- 搜索 ----------------
    def _query(self, qvec, scope, fmt, top, min_score=0.0):
        con = db.connect()
        rows = db.search_rows(con, None if scope in (None, "", "all") else scope)
        if fmt and fmt not in ("全部", "all"):
            allow = set(FMT_MAP.get(fmt, []))
            rows = [r for r in rows if r[2] in allow]
        if not rows:
            con.close()
            return {"results": [], "candidates": 0, "ms": 0}
        vec = _vectors()
        ids = np.fromiter((r[0] for r in rows), dtype=np.int64, count=len(rows))
        valid = ids < len(vec)
        ids = ids[valid]
        rows = [r for r, v in zip(rows, valid) if v]
        if len(ids) == 0:
            con.close()
            return {"results": [], "candidates": 0, "ms": 0}
        import time
        t0 = time.perf_counter()
        scores = vec[ids] @ qvec
        ms = (time.perf_counter() - t0) * 1000
        # 先按阈值过滤，再取前 top 个
        keep = np.nonzero(scores >= float(min_score or 0))[0]
        if len(keep) == 0:
            con.close()
            return {"results": [], "candidates": len(rows), "ms": round(ms),
                    "above": 0, "threshold": min_score}
        s_keep = scores[keep]
        k = min(top, len(keep))
        sub = np.argpartition(-s_keep, k - 1)[:k]
        idx = keep[sub[np.argsort(-s_keep[sub])]]
        out = []
        for i in idx:
            vr, path, ext, page, pages, w, h = rows[int(i)]
            out.append({
                "path": path,
                "name": os.path.basename(path),
                "dir": os.path.dirname(path),
                "ext": ext.lstrip(".").upper(),
                "page": page,
                "pages": pages,
                "w": w, "h": h,
                "score": round(float(scores[int(i)]), 4),
            })
        con.close()
        return {"results": out, "candidates": len(rows), "ms": round(ms),
                "above": int(len(keep)), "threshold": min_score}

    def search_image(self, data_url, scope="all", fmt="全部", top=24, min_score=0.0, text=""):
        try:
            b64 = data_url.split(",", 1)[-1]
            img = Image.open(io.BytesIO(base64.b64decode(b64)))
            img.load()
            q = _emb_get().encode([img])[0]
            res = self._query(q, scope, fmt, top, min_score)
            if not (text and str(text).strip()):
                return res
            return self._fuse_text(res, text, scope, fmt, top)
        except Exception as e:  # noqa: BLE001
            return {"error": f"{type(e).__name__}: {e}"}

    def _fuse_text(self, res, text, scope, fmt, top):
        """图文融合：视觉 0.6 + 文字 0.4。"""
        hits = self._text_hits(text, scope)
        if not hits:
            return res
        con = db.connect()
        merged = {}
        for r in res.get("results", []):
            merged[r["path"]] = dict(r, visual=float(r.get("score") or 0.0),
                                     text_score=0.0, match=None)
        for doc_id, h in hits.items():
            row = con.execute("SELECT path, pages FROM docs WHERE id=?", (doc_id,)).fetchone()
            if not row:
                continue
            path, pages = row
            ext = os.path.splitext(path)[1].lower()
            if fmt and fmt not in ("全部", "all") and ext not in FMT_MAP.get(fmt, []):
                continue
            item = merged.get(path)
            if item is None:
                item = {"path": path, "name": os.path.basename(path),
                        "dir": os.path.dirname(path), "ext": ext.lstrip(".").upper(),
                        "page": 0, "pages": pages or 1, "w": None, "h": None,
                        "visual": 0.0, "text_score": 0.0, "match": None}
                merged[path] = item
            item["text_score"] = h["score"]
            item["match"] = {"kind": h["kind"], "snippet": h["snippet"]}
        con.close()

        out = []
        for it in merged.values():
            score = 0.6 * it["visual"] + 0.4 * it["text_score"]
            if it["visual"] == 0 and it["text_score"] >= 0.9:
                score = max(score, 0.55)
            if it["visual"] < 0.3 and it["text_score"] == 0:
                continue
            it["score"] = round(score, 4)
            it.pop("visual", None)
            it.pop("text_score", None)
            out.append(it)
        out.sort(key=lambda r: -r["score"])
        return {"results": out[:top], "candidates": len(out),
                "ms": res.get("ms", 0), "above": len(out),
                "threshold": 0, "fused": True}

    # ---------------- 文字检索 ----------------
    def _text_hits(self, q, scope=None, limit=400):
        """在文件名 / 正文 / 图层名里找，返回 {doc_id: {score, kind, snippet}}。"""
        match = textindex.build_match(q)
        if not match:
            return {}
        con = db.connect()
        where, args = [], []
        if scope and scope not in ("", "all"):
            where.append("d.path LIKE ?")
            args.append(scope + "%")
        cond = (" AND " + where[0]) if where else ""
        hits = {}

        def push(doc_id, rank, kind, snippet):
            score = max(0.35, 0.95 - rank * 0.02)
            cur = hits.get(doc_id)
            if cur is None or score > cur["score"]:
                hits[doc_id] = {"score": score, "kind": kind, "snippet": snippet}

        try:
            rows = con.execute(
                "SELECT f.doc_id FROM fts_name f JOIN docs d ON d.id=f.doc_id "
                f"WHERE fts_name MATCH ?{cond} ORDER BY rank LIMIT 120",
                [match] + args).fetchall()
            for i, (doc_id,) in enumerate(rows):
                push(doc_id, i, "文件名", "")

            rows = con.execute(
                "SELECT t.doc_id, MIN(t.page_id) AS pid FROM fts_text t "
                "JOIN docs d ON d.id=t.doc_id "
                f"WHERE fts_text MATCH ?{cond} GROUP BY t.doc_id ORDER BY rank LIMIT 200",
                [match] + args).fetchall()
            for i, (doc_id, pid) in enumerate(rows):
                ex = con.execute("SELECT excerpt FROM text_excerpt WHERE page_id=?",
                                 (pid,)).fetchone()
                push(doc_id, i, "正文", (ex[0] if ex else ""))

            rows = con.execute(
                "SELECT DISTINCT l.doc_id FROM fts_layer l JOIN docs d ON d.id=l.doc_id "
                f"WHERE fts_layer MATCH ?{cond} LIMIT 120",
                [match] + args).fetchall()
            for i, (doc_id,) in enumerate(rows):
                push(doc_id, i, "图层", "")
        finally:
            con.close()
        return hits

    def search_text(self, q, scope="all", fmt="全部", top=60, min_score=0.0):
        """纯文字检索（文件名 + PDF/AI 正文 + PSD 图层名）。"""
        hits = self._text_hits(q, scope)
        if not hits:
            return {"results": [], "candidates": 0, "ms": 0, "text": True}
        con = db.connect()
        ids = list(hits.keys())
        out = []
        for doc_id in ids:
            row = con.execute("SELECT path, pages FROM docs WHERE id=?", (doc_id,)).fetchone()
            if not row:
                continue
            path, pages = row
            ext = os.path.splitext(path)[1].lower()
            if fmt and fmt not in ("全部", "all") and ext not in FMT_MAP.get(fmt, []):
                continue
            h = hits[doc_id]
            out.append({
                "path": path, "name": os.path.basename(path), "dir": os.path.dirname(path),
                "ext": ext.lstrip(".").upper(), "page": 0, "pages": pages or 1,
                "w": None, "h": None, "score": round(h["score"], 4),
                "match": {"kind": h["kind"], "snippet": h["snippet"]},
            })
        con.close()
        out.sort(key=lambda r: -r["score"])
        total = len(out)
        return {"results": out[:top], "candidates": total, "ms": 0, "text": True,
                "above": total, "threshold": min_score}

    def thumb(self, path, page=0):
        try:
            return {"url": make_thumb(path, int(page))}
        except Exception as e:  # noqa: BLE001
            return {"error": f"{type(e).__name__}: {e}"}

    def grab_clipboard(self):
        """走独立进程读剪贴板，避免剪贴板被占用时卡死主界面。"""
        import shutil
        import subprocess
        import tempfile

        tmp = os.path.join(tempfile.gettempdir(), "tyl_clip.png")
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass

        # 脚本放到纯 ASCII 路径下，避免中文路径导致 powershell -File 找不到文件
        src_script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                  "tools", "getclip.ps1")
        tmp_script = os.path.join(tempfile.gettempdir(), "tyl_getclip.ps1")
        try:
            shutil.copyfile(src_script, tmp_script)
        except Exception as e:  # noqa: BLE001
            return {"error": f"准备剪贴板脚本失败：{e}"}

        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-Sta", "-ExecutionPolicy", "Bypass",
                 "-File", tmp_script, "-Out", tmp],
                capture_output=True, timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired:
            return {"error": "读取剪贴板超时，请重试"}
        except Exception as e:  # noqa: BLE001
            return {"error": f"读取剪贴板失败：{e}"}

        if r.returncode == 2:
            return {"error": "剪贴板里没有图片"}
        if r.returncode != 0 or not os.path.exists(tmp):
            msg = (r.stderr or b"").decode("utf-8", "ignore").strip()[:120]
            return {"error": "读取剪贴板失败" + (f"：{msg}" if msg else "")}
        try:
            img = Image.open(tmp)
            img.load()
            buf = io.BytesIO()
            img.convert("RGB").save(buf, "PNG")
            return {"url": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()}
        except Exception as e:  # noqa: BLE001
            return {"error": f"{type(e).__name__}: {e}"}

    def search_upload(self, name, data, scope="all", fmt="全部", top=24, min_score=0.0):
        """拖进来 / 粘贴进来的文件：落临时文件后取图再检索。"""
        import tempfile
        ext = os.path.splitext(name or "")[1].lower()
        if ext not in config.ALL_EXTS:
            return {"error": f"暂不支持 {ext or '该类型'}，支持：图片 / PDF / AI / PSD"}
        try:
            raw = base64.b64decode(data.split(",", 1)[-1])
        except Exception as e:  # noqa: BLE001
            return {"error": f"文件内容读取失败：{e}"}

        tmp = os.path.join(tempfile.gettempdir(),
                           "tyl_upload" + hashlib.md5(raw[:4096]).hexdigest()[:10] + ext)
        try:
            with open(tmp, "wb") as f:
                f.write(raw)
            pages = extract.extract(tmp, ext, len(raw))
            img = pages[0][0]
            q = _emb_get().encode([img])[0]
            res = self._query(q, scope, fmt, top, min_score)
            res["query_url"] = _to_data_url(img, 420, 76)
            res["query_name"] = name
            return res
        except Exception as e:  # noqa: BLE001
            return {"error": f"打不开这个文件：{type(e).__name__}: {e}"}
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass

    # ---------------- 自报日志 ----------------
    def ui_log(self, msg):
        """前端把关键事件写进 data/ui.log，便于排查"界面到底加载到哪一步"。"""
        try:
            with open(config.DATA / "ui.log", "a", encoding="utf-8") as f:
                import datetime
                f.write(f"{datetime.datetime.now():%H:%M:%S} {msg}\n")
        except Exception:
            pass
        return {"ok": True}

    # ---------------- 文件操作 ----------------
    def open_file(self, path):
        try:
            os.startfile(path)  # noqa: S606
            return {"ok": True}
        except Exception as e:  # noqa: BLE001
            return {"error": str(e)}

    def reveal(self, path):
        try:
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            return {"ok": True}
        except Exception as e:  # noqa: BLE001
            return {"error": str(e)}

    def copy_path(self, path):
        try:
            cmd = f'Set-Clipboard -LiteralPath "{path}"'
            subprocess.run(["powershell", "-NoProfile", "-Command", cmd], timeout=10,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return {"ok": True}
        except Exception as e:  # noqa: BLE001
            return {"error": str(e)}

    # ---------------- 设置 ----------------
    def set_setting(self, key, value):
        if key not in SETTING_KEYS:
            return {"error": f"unknown setting: {key}"}
        if key == "autostart":
            r = self.set_autostart(bool(value))
            if r.get("error"):
                return r
        self.settings[key] = value
        save_settings(self.settings)
        return {"ok": True, key: value}

    def set_scope(self, scope):
        self.settings["scope"] = scope
        save_settings(self.settings)

    def set_close_mode(self, mode):
        self.settings["close_mode"] = mode
        save_settings(self.settings)
        return {"ok": True}

    def add_root(self, path):
        p = os.path.normpath(str(path or "").strip().strip('"'))
        if not p:
            return {"error": "路径为空"}
        if not os.path.isdir(p):
            return {"error": f"目录不存在：{p}"}
        for r in self.settings["roots"]:
            if os.path.normcase(r) == os.path.normcase(p):
                return {"error": "这个目录已经在索引里了"}
        self.settings["roots"].append(p)
        save_settings(self.settings)
        return {"ok": True, "roots": self.settings["roots"]}

    def remove_root(self, path):
        p = os.path.normpath(str(path or "").strip())
        before = len(self.settings["roots"])
        self.settings["roots"] = [r for r in self.settings["roots"]
                                  if os.path.normcase(r) != os.path.normcase(p)]
        if len(self.settings["roots"]) == before:
            return {"error": "没找到这个索引位置"}
        save_settings(self.settings)
        return {"ok": True, "roots": self.settings["roots"]}

    # ---------------- 索引维护 ----------------
    def clear_thumbs(self):
        import shutil
        n = 0
        if config.THUMB_DIR.exists():
            n = len(list(config.THUMB_DIR.glob("*.jpg")))
            shutil.rmtree(config.THUMB_DIR, ignore_errors=True)
        config.THUMB_DIR.mkdir(parents=True, exist_ok=True)
        return {"ok": True, "removed": n}

    def open_index_dir(self):
        try:
            os.startfile(str(config.INDEX_DIR))  # noqa: S606
            return {"ok": True, "index_dir": str(config.INDEX_DIR)}
        except Exception as e:  # noqa: BLE001
            return {"error": str(e)}

    def rebuild_index(self):
        """清空向量与页记录，把所有文件重新置为待建库。"""
        if JOB.state in ("running", "paused"):
            return {"error": "扫描进行中，请先停止"}
        con = db.connect()
        try:
            con.execute("DELETE FROM pages")
            con.execute("UPDATE docs SET status='pending', pages=0")
            con.commit()
        finally:
            con.close()
        try:
            if config.VEC_PATH.exists():
                config.VEC_PATH.unlink()
        except OSError as e:
            return {"error": f"删除向量文件失败：{e}"}
        _vec_cache["len"] = -1
        _vec_cache["arr"] = None
        return {"ok": True}

    def set_autostart(self, enabled):
        """写 HKCU 的 Run 键，实现真正的开机自启。"""
        import winreg
        name = "图源录"
        bat = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "启动图源录.bat")
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Run",
                                0, winreg.KEY_SET_VALUE) as k:
                if enabled:
                    winreg.SetValueEx(k, name, 0, winreg.REG_SZ, f'"{bat}"')
                else:
                    try:
                        winreg.DeleteValue(k, name)
                    except FileNotFoundError:
                        pass
            return {"ok": True, "enabled": bool(enabled)}
        except Exception as e:  # noqa: BLE001
            return {"error": f"写注册表失败：{e}"}

    # ---------------- 文字索引任务 ----------------
    def text_index_start(self, workers=6):
        return TJOB.start(workers)

    def text_index_pause(self):
        return TJOB.pause()

    def text_index_resume(self):
        return TJOB.resume()

    def text_index_stop(self):
        return TJOB.stop()

    def text_index_status(self):
        st = TJOB.status()
        con = db.connect()
        st["ok_docs"] = con.execute(
            "SELECT COUNT(*) FROM docs WHERE status='ok'").fetchone()[0]
        st["text_docs"] = con.execute(
            "SELECT COUNT(*) FROM docs WHERE status='ok' AND text_state!=0").fetchone()[0]
        con.close()
        return st

    # ---------------- 窗口控制 ----------------
    def minimize(self):
        try:
            self.window.minimize()
        except Exception:
            pass
        return {"ok": True}

    def close_action(self, act):
        if act == "tray":
            self.window.hide()
            if self.tray:
                self.tray.show()
        else:
            self.quit()
        return {"ok": True}

    def quit(self):
        self._closing = True
        self._quit.set()
        try:
            if self.tray:
                self.tray.stop()
        except Exception:
            pass
        try:
            if self.window:
                self.window.destroy()
        except Exception:
            pass
        return {"ok": True}
