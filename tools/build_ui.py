"""从设计原型生成桌面端页面：去掉演示数据相关的装饰，注入真实前端脚本。

设计稿在 L:\\轻量工作\\图源录-界面原型-1440.html，每次改设计后重跑本脚本即可。
"""
import re
from pathlib import Path

SRC = Path(r"L:\轻量工作\图源录-界面原型-1440.html")
OUT = Path(__file__).resolve().parent.parent / "app" / "ui" / "index.html"

OVERRIDE = """
<style>
  /* 桌面窗口里铺满，不要外边距和圆角 */
  body { padding: 0; overflow: hidden; background: #0b0d10; }
  .stage { width: 100vw; height: 100vh; }
  .app { width: 100vw; height: 100vh; border-radius: 0; border: 0; box-shadow: none; }
  .caption { display: none; }
  .thumb img { display: block; }
  /* 让筛选栏在窄窗口/高缩放下不挤成一列字 */
  .filters { flex-wrap: wrap; row-gap: 6px; }
  .filters .lab { flex: 0 0 auto; white-space: nowrap; }
  .filters .seg { flex: 0 0 auto; }
  .scope-pill { flex: 0 0 auto; white-space: nowrap; max-width: 46vw; overflow: hidden; text-overflow: ellipsis; }
  #simRange { flex: 0 0 172px; }
  /* 开源组件卡：组件名不换行，说明列自适应 */
  #pageSettings .sc:last-child .row .k { width: 132px; white-space: nowrap; flex: 0 0 132px; }
  #pageSettings .sc:last-child .row .v { text-align: left; margin-left: 0; }
  #app.dragging::after {
    content: "松手即可搜索";
    position: fixed; inset: 0; display: grid; place-items: center;
    border: 2px dashed #6ea8fe; background: rgba(110,168,254,.07);
    color: #cfe1ff; font-size: 15px; letter-spacing: 1px; z-index: 60; pointer-events: none;
  }
  /* 浮动对比窗 */
  .float-preview {
    position: fixed; z-index: 70; width: 240px;
    background: #14181d; border: 1px solid #3a4351; border-radius: 10px;
    box-shadow: 0 20px 56px rgba(0,0,0,.62), 0 0 0 1px rgba(0,0,0,.4);
    overflow: hidden; user-select: none; touch-action: none;
  }
  .float-preview.hidden { display: none; }
  .fp-bar {
    display: flex; align-items: center; gap: 4px; height: 26px; padding: 0 5px 0 9px;
    background: #1b212a; border-bottom: 1px solid #262d36; cursor: move;
  }
  .fp-title { flex: 1; font-size: 10.5px; color: #8b97a4; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .fp-bar button {
    width: 19px; height: 19px; border: 0; border-radius: 4px; background: transparent;
    color: #7b8794; font-size: 10px; cursor: pointer; display: grid; place-items: center;
  }
  .fp-bar button:hover { background: #2b323b; color: #fff; }
  .fp-body img { display: block; width: 100%; height: auto; background: #0b0e12; }
  /* 扫描中的动态小图标：文件 + 上下滑动的扫描线 */
  .scan-anim {
    position: relative; display: inline-block; width: 13px; height: 17px;
    border: 1px solid #4a83e6; border-radius: 2px; overflow: hidden;
    vertical-align: -3px; margin-left: 8px; background: rgba(74,131,230,.10);
  }
  .scan-anim::before {
    content: ""; position: absolute; left: -1px; right: -1px; height: 2px;
    background: linear-gradient(90deg, transparent, #8fc0ff, transparent);
    box-shadow: 0 0 6px rgba(143,192,255,.9);
    animation: sa-sweep 1.3s ease-in-out infinite alternate;
  }
  .scan-anim::after {
    content: ""; position: absolute; left: 3px; top: 4px; width: 5px; height: 1px;
    background: #3f5f8f; box-shadow: 0 3px 0 #3f5f8f, 0 6px 0 #3f5f8f;
  }
  @keyframes sa-sweep { from { top: -2px; } to { top: 100%; } }
  /* 建库进度条：橙色轨道 + 蓝色进度，两端圆角（只给视觉，不显示百分比） */
  .prog {
    display: inline-block; width: 240px; height: 8px; border-radius: 999px;
    background: linear-gradient(90deg, #e8981c, #f5b53f);
    overflow: hidden; vertical-align: middle;
  }
  .prog > i {
    display: block; height: 100%; border-radius: 999px; min-width: 2px;
    background: linear-gradient(90deg, #2196d4, #2ea8e6);
    transition: width .35s ease;
  }
  td.status-cell { white-space: nowrap; }
  /* 结果卡上的文字命中提示 */
  .mt {
    margin-top: 4px; font-size: 10px; color: #7f8b99; white-space: nowrap;
    overflow: hidden; text-overflow: ellipsis;
  }
  .mt .mk {
    display: inline-block; margin-right: 5px; padding: 0 4px; border-radius: 3px;
    font-size: 9px; line-height: 14px; color: #d5e4ff;
    background: rgba(110,168,254,.18); border: 1px solid rgba(110,168,254,.35);
  }
</style>
"""

STORAGE_CARD = """<section class="sc wide">
              <div class="hd"><h3>存储与引擎</h3><span class="muted">本地索引</span></div>
              <div class="bd"><div id="storeStats"></div></div>
            </section>

            <section class="sc wide">
              <div class="hd"><h3>开源组件</h3><span class="muted">图源录只是这些项目的使用者，未修改其源码</span></div>
              <div class="bd" style="display:grid;grid-template-columns:1fr 1fr;gap:0 28px">
                <div>
                  <div class="row"><span class="k">DINOv2 ViT-S/14</span><span class="v">图像向量化 · Apache-2.0 · Meta AI</span></div>
                  <div class="row"><span class="k">ONNX Runtime</span><span class="v">模型推理 · MIT · Microsoft</span></div>
                  <div class="row"><span class="k">PyMuPDF / MuPDF</span><span class="v">PDF、AI 渲染 · AGPL-3.0 · Artifex</span></div>
                  <div class="row"><span class="k">Pillow</span><span class="v">图片解码 · HPND</span></div>
                </div>
                <div>
                  <div class="row"><span class="k">psd-tools</span><span class="v">PSD 缩略图 · MIT</span></div>
                  <div class="row"><span class="k">pillow-heif / libheif</span><span class="v">HEIC 解码 · BSD-3 / LGPL-3</span></div>
                  <div class="row"><span class="k">NumPy</span><span class="v">向量运算 · BSD-3-Clause</span></div>
                  <div class="row"><span class="k">Python</span><span class="v">运行时 · PSF-2.0</span></div>
                </div>
              </div>
              <div class="bd" style="border-top:1px solid rgba(255,255,255,.045);padding-top:12px">
                <div class="row" style="align-items:flex-start">
                  <span class="k" style="width:auto;color:#e0a83a">注意</span>
                  <span class="v" style="margin-left:0;text-align:left;line-height:1.7">
                    PyMuPDF / MuPDF 是 <b>AGPL-3.0</b>：自己用没问题，对外分发安装包时需一并开源或向 Artifex 购买商业许可。<br>
                    界面外壳使用系统自带的 Edge 内核（Chromium / WebView2），不计入本项目依赖。
                  </span>
                </div>
              </div>
            </section>"""


def main():
    html = SRC.read_text(encoding="utf-8")

    # 1. 删除底部说明文字
    html = re.sub(r'<p class="caption">.*?</p>\s*', "", html, flags=re.S)
    html = html.replace(" · 界面原型 1440×900</title>", "</title>")
    # 2. 删掉原型里的“模拟粘贴”链接（桌面端用真实剪贴板）
    html = re.sub(r'<span class="sp">·</span>\s*<a id="btnFakePaste">.*?</a>', "", html, flags=re.S)
    # 3. 存储卡片换成实时数据容器
    html = re.sub(r'<section class="sc wide">\s*<div class="hd"><h3>存储与引擎</h3>.*?</section>',
                  STORAGE_CARD, html, count=1, flags=re.S)
    # 4. 注入样式覆盖
    html = html.replace("</head>", OVERRIDE + "</head>", 1)
    # 4.1 去掉还没实现的排序控件（避免死按钮）
    html = re.sub(r'<span class="lab">排序</span>\s*<div class="seg">\s*<button class="on">相似度</button>\s*'
                  r'<button>修改时间</button>\s*<button>文件大小</button>\s*</div>', "", html, count=1)
    # 4.3 在格式与范围之间插入相似度阈值滑条
    html = html.replace(
        '<span class="scope-pill" id="scopePill">',
        '<span class="lab">相似度</span>\n'
        '          <span style="display:inline-flex;align-items:center;gap:6px;white-space:nowrap;flex:0 0 auto">'
        '<input type="range" id="simRange" min="0" max="95" step="5" value="80" '
        'style="width:172px;accent-color:#6ea8fe;cursor:pointer">'
        '<span id="simVal" style="font-size:11px;color:#8b97a4;width:30px">80%</span></span>\n'
        '          <span class="scope-pill" id="scopePill">', 1)
    # 4.4 去掉"托盘图标徽标"（浏览器壳没有托盘，不做假开关）
    html = re.sub(r'<div class="row"><span class="k">托盘图标徽标</span>.*?</div>\s*',
                  "", html, count=1, flags=re.S)
    # 4.5 无边框窗口：让自绘标题栏可以拖动
    html = html.replace('<header class="titlebar">',
                        '<header class="titlebar pywebview-drag-region">', 1)
    # 5. 用真实脚本替换原型的演示脚本
    idx = html.rfind("<script>")
    assert idx > 0, "找不到脚本块"
    import time
    v = int(time.time())
    html = (html[:idx]
            + f'<script src="bridge.js?v={v}"></script>\n<script src="app.js?v={v}"></script>\n</body>\n</html>\n')

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html, encoding="utf-8")
    print(f"生成 {OUT}  ({len(html)/1024:.1f} KB)")


if __name__ == "__main__":
    main()
