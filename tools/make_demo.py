"""生成一套演示素材，用于截图 / 试用，不包含任何真实文件。

用法：
    python tools/make_demo.py D:\\demo-assets
"""
import os
import random
import sys

from PIL import Image, ImageDraw, ImageFont

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
]

PALETTES = [
    ((19, 34, 29), (226, 174, 76), (233, 227, 212)),
    ((18, 33, 61), (127, 178, 255), (226, 235, 245)),
    ((192, 57, 43), (247, 233, 214), (142, 42, 32)),
    ((236, 232, 224), (62, 93, 76), (43, 42, 38)),
]


def font(size):
    for p in FONT_CANDIDATES:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def poster(path, title, subtitle, palette, w=1400, h=900):
    bg, accent, fg = palette
    img = Image.new("RGB", (w, h), bg)
    d = ImageDraw.Draw(img)
    # 抽象几何
    d.ellipse((w * 0.62, h * 0.12, w * 0.62 + 300, h * 0.12 + 300), fill=accent)
    d.rectangle((w * 0.07, h * 0.62, w * 0.07 + w * 0.36, h * 0.62 + 8), fill=fg)
    d.rectangle((w * 0.07, h * 0.70, w * 0.07 + w * 0.26, h * 0.70 + 5), fill=fg)
    for i in range(3):
        d.line((w * 0.55, h * (0.55 + i * 0.06), w * 0.92, h * (0.55 + i * 0.06)),
               fill=fg, width=3)
    d.text((w * 0.07, h * 0.14), title, font=font(64), fill=fg)
    d.text((w * 0.07, h * 0.28), subtitle, font=font(34), fill=fg)
    img.save(path, quality=88)


def page_pdf(path, title, lines, palette):
    import pymupdf
    bg, accent, fg = palette
    doc = pymupdf.open()
    for n in range(2):
        page = doc.new_page(width=595, height=842)
        page.draw_rect(pymupdf.Rect(0, 0, 595, 90), color=None, fill=(bg[0] / 255, bg[1] / 255, bg[2] / 255))
        page.insert_text((48, 55), title, fontsize=22, color=(0.95, 0.93, 0.88))
        page.draw_rect(pymupdf.Rect(48, 140, 547, 420), color=None,
                       fill=(accent[0] / 255, accent[1] / 255, accent[2] / 255))
        y = 460
        for ln in lines:
            page.insert_text((48, y), ln, fontsize=12, color=(0.2, 0.2, 0.2))
            y += 22
        page.insert_text((48, 800), f"第 {n + 1} 页 · 演示文档", fontsize=9, color=(0.5, 0.5, 0.5))
    doc.save(path, deflate=True)
    doc.close()


def main(out):
    random.seed(20241204)
    os.makedirs(out, exist_ok=True)
    os.makedirs(os.path.join(out, "海报"), exist_ok=True)
    os.makedirs(os.path.join(out, "画册"), exist_ok=True)

    items = [
        ("海报", "秋季品牌主视觉.png", "秋季品牌主视觉", "Autumn Brand Key Visual", PALETTES[0]),
        ("海报", "活动KV_横版.jpg", "秋季活动主视觉", "Campaign Key Visual", PALETTES[2]),
        ("海报", "产品发布海报.jpg", "新品发布", "Product Launch Poster", PALETTES[1]),
        ("海报", "品牌海报_B版.png", "品牌海报 B 版", "Brand Poster Variant B", PALETTES[3]),
        ("画册", "画册封面.jpg", "品牌画册", "Brand Brochure Cover", PALETTES[1]),
        ("画册", "画册内页_01.jpg", "内页版式", "Brochure Spread 01", PALETTES[3]),
        ("画册", "画册内页_02.png", "内页版式", "Brochure Spread 02", PALETTES[0]),
    ]
    for sub, name, t, s, pal in items:
        poster(os.path.join(out, sub, name), t, s, pal)

    page_pdf(os.path.join(out, "画册", "品牌手册_v3.pdf"), "品牌手册 v3",
             ["品牌理念与视觉基调", "标志使用规范", "色彩与字体规范", "应用示例与版式"], PALETTES[0])
    page_pdf(os.path.join(out, "画册", "产品说明.pdf"), "产品说明",
             ["产品定位", "核心卖点", "使用场景", "附录"], PALETTES[1])

    n = sum(len(files) for _, _, files in os.walk(out))
    print(f"演示素材已生成：{out}（{n} 个文件）")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "demo-assets"))
