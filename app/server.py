"""本地 HTTP 服务：静态页面 + JSON API。界面通过 fetch 调用，不依赖 WebView 桥接。"""
import json
import mimetypes
import os
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .api import Api

UI_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui")
_api = Api()
LAST_HIT = [time.time()]      # 最近一次界面请求时间，用于"空闲时建库"


def get_api() -> Api:
    """给 run.py 用：拿和服务共用的那个 Api 实例。"""
    return _api


class Handler(BaseHTTPRequestHandler):
    server_version = "Tuyuanlu/0.1"

    def log_message(self, fmt, *args):  # 安静一点
        pass

    # ---------- 静态文件 ----------
    def do_GET(self):
        LAST_HIT[0] = time.time()
        path = self.path.split("?")[0]
        if path == "/":
            path = "/index.html"
        full = os.path.normpath(os.path.join(UI_DIR, path.lstrip("/")))
        if not full.startswith(UI_DIR) or not os.path.isfile(full):
            self.send_error(404)
            return
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        with open(full, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text/") else ""))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    # ---------- API ----------
    def do_POST(self):
        LAST_HIT[0] = time.time()
        if not self.path.startswith("/api/"):
            self.send_error(404)
            return
        method = self.path[5:].split("?")[0]
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            body = {}
        try:
            fn = getattr(_api, method, None)
            if fn is None or method.startswith("_"):
                raise AttributeError(f"unknown api: {method}")
            if isinstance(body, dict):
                result = fn(**body)
            elif isinstance(body, list):
                result = fn(*body)
            else:
                result = fn(body)
            payload = json.dumps({"ok": True, "data": result}, ensure_ascii=False).encode("utf-8")
            status = 200
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            payload = json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"},
                                 ensure_ascii=False).encode("utf-8")
            status = 500
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def _idle_watcher(stop_event, idle_seconds=180):
    """空闲时自动建库：界面 3 分钟没动作、且积压时，按「定期扫描」间隔以 low 档跑。"""
    import time as _t
    last_auto = [0.0]
    while not stop_event.is_set():
        _t.sleep(30)
        try:
            from .scanner import JOB
            s = _api.settings
            if not s.get("idle_index", True):
                continue
            if JOB.state in ("running", "paused"):
                continue
            if _t.time() - LAST_HIT[0] < idle_seconds:
                continue
            gap = float(s.get("interval_min") or 15) * 60
            if _t.time() - last_auto[0] < gap:
                continue
            from . import db
            con = db.connect()
            left = con.execute("SELECT COUNT(*) FROM docs WHERE status='pending'").fetchone()[0]
            con.close()
            if left > 0:
                JOB.start("low", None, roots=s.get("roots") or [],
                          excludes=s.get("exclude") or [],
                          limit_mbps=s.get("limit_mbps") or 0)
                last_auto[0] = _t.time()
        except Exception:
            traceback.print_exc()


def start(port=0):
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    stop_event = threading.Event()
    threading.Thread(target=_idle_watcher, args=(stop_event,), daemon=True).start()
    return srv, srv.server_address[1]
