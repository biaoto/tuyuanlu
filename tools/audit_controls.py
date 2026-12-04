"""审计：找出页面里存在、但 app.js 没有绑定事件的控件。

    python tools/audit_controls.py
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "app" / "ui" / "index.html"
JS = ROOT / "app" / "ui" / "app.js"

html = UI.read_text(encoding="utf-8")
js = JS.read_text(encoding="utf-8")

# 只挑可交互标签
tags = re.findall(r"<(button|input|select|a|label)\b[^>]*>", html)
ids = []
for t in re.finditer(r"<(?P<tag>button|input|select|a|label)\b(?P<attrs>[^>]*)>", html):
    attrs = m = None
    tag, attrs = m.group("tag") if False else None, None
    tag = None
# 上面的写法太绕，直接重来
ids = []
for m in re.finditer(r"<(?P<tag>button|input|select|a|label)\b(?P<attrs>[^>]*)>", html):
    tag = m.group("tag")
    attrs = m.group("attrs")
    idm = re.search(r'id="([^"]+)"', attrs)
    cls = re.search(r'class="([^"]+)"', attrs)
    typ = re.search(r'type="([^"]+)"', attrs)
    if idm:
        ids.append((tag, idm.group(1), typ.group(1) if typ else ""))
    elif tag == "input" and (cls is None):
        ids.append((tag, "(无 id)", typ.group(1) if typ else ""))

# 绑定检查：app.js 里是否出现这个 id 或通过 data-* 委托
def wired(i):
    if i.startswith("("):
        return None
    if i in js:
        return True
    return False

print(f"页面可交互元素 {len(ids)} 个：\n")
groups = {}
for tag, i, typ in ids:
    ok = wired(i)
    if ok is None:
        continue
    groups.setdefault(ok, []).append(f"{tag}#{i}" + (f"[{typ}]" if typ else ""))

print("已绑定：")
for x in groups.get(True, []):
    print("  ✓", x)
print("\n未绑定：")
for x in groups.get(False, []):
    print("  ✗", x)

# 再看没有 id 的控件（开关、下拉）
print("\n没有 id 的控件（需人工核对）：")
for m in re.finditer(r'<label class="switch"><input type="checkbox"[^>]*>', html):
    print("  ?", m.group(0)[:80])
for m in re.finditer(r'<select[^>]*>(?:(?!</select>).)*?</select>', html, re.S):
    s = re.sub(r"\s+", " ", m.group(0))[:90]
    print("  ?", s)
