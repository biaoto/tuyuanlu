"""图源录 桌面端入口：本地 HTTP 服务 + Edge 应用窗口。

不依赖 WebView2 的桥接（pywebview 在部分机器上会卡死 UI 线程），
用浏览器内核自己开一个无地址栏的应用窗口，稳定性更好。
"""
import os
import socket
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(BASE, "data", "edge-profile")
LOG = os.path.join(BASE, "data", "run.log")

EDGE_PATHS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def setup_logging():
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    f = open(LOG, "a", encoding="utf-8", buffering=1)
    sys.stdout = f
    sys.stderr = f
    print(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} 启动 ===")


def port_alive(port: int) -> bool:
    """端口上已经有服务在监听就视为已有实例。"""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.6):
            return True
    except OSError:
        return False


def find_edge():
    for p in EDGE_PATHS:
        if os.path.exists(p):
            return p
    return None


def reset_edge_zoom(profile_dir):
    """清掉 Edge 按站点记住的缩放，保证每次都以 100% 打开。"""
    import json
    pref = os.path.join(profile_dir, "Default", "Preferences")
    if not os.path.exists(pref):
        return
    try:
        with open(pref, encoding="utf-8") as f:
            data = json.load(f)
        part = data.get("partition")
        if isinstance(part, dict) and "per_host_zoom_levels" in part:
            part.pop("per_host_zoom_levels", None)
            with open(pref, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            print("已重置浏览器记忆的缩放", flush=True)
    except Exception:
        pass


def open_window(url):
    edge = find_edge()
    if not edge or os.environ.get("TYL_NO_WINDOW") == "1":
        import webbrowser
        webbrowser.open(url)
        return None
    w, h, x, y = window_geometry()
    print(f"窗口 {w}x{h} @ ({x},{y})", flush=True)
    os.makedirs(PROFILE, exist_ok=True)
    reset_edge_zoom(PROFILE)
    return subprocess.Popen([
        edge,
        f"--app={url}",
        f"--window-size={w},{h}",
        f"--window-position={x},{y}",
        f"--user-data-dir={PROFILE}",
        "--no-first-run",
        "--no-default-browser-check",
    ])


def window_geometry(design_w=1440, design_h=900):
    """按屏幕可用区域和 DPI 缩放，算出能放下的窗口尺寸与位置（单位：DIP）。"""
    try:
        import ctypes
        u = ctypes.windll.user32
        sw, sh = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
        try:
            dpi = u.GetDpiForSystem()
        except Exception:
            dpi = 96
        scale = dpi / 96.0
        usable_w = sw / scale
        usable_h = sh / scale - 70          # 扣掉任务栏
        w = min(design_w, int(usable_w - 40))
        h = min(design_h, int(usable_h - 30))
        x = max(0, int((usable_w - w) / 2))
        y = max(0, int((usable_h - h) / 2))
        return w, h, x, y
    except Exception:
        return design_w, design_h, 90, 40


def focus_existing_window() -> bool:
    """已有窗口就直接切到前台，避免开出第二个窗口。"""
    try:
        import ctypes
        u = ctypes.windll.user32
        hwnd = u.FindWindowW(None, "图源录")
        if not hwnd:
            return False
        u.ShowWindow(hwnd, 9)          # SW_RESTORE
        u.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


def main():
    setup_logging()
    port = int(os.environ.get("TYL_PORT", "8765"))
    url = f"http://127.0.0.1:{port}/index.html"

    # 已经在跑：不再起第二个服务，只把窗口叫出来
    if port_alive(port):
        if focus_existing_window():
            print("已有实例在运行，已切到前台", flush=True)
            return 0
        print("已有实例在运行，新开窗口", flush=True)
        proc = open_window(url)
        if proc:
            proc.wait()
        return 0

    from app.server import start
    srv, port = start(port)
    url = f"http://127.0.0.1:{port}/index.html"
    print(f"服务已启动: {url}", flush=True)

    proc = open_window(url)
    if proc is None:
        print("按 Ctrl+C 结束服务")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    else:
        try:
            proc.wait()
        except KeyboardInterrupt:
            pass

    srv.shutdown()
    print("已退出", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
