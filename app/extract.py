"""取图层：把各种格式变成一个或几个 PIL 图像（每页一张）。"""
import os
import warnings

import pymupdf
from PIL import Image, ImageFile
from PIL.Image import DecompressionBombWarning

from . import config

ImageFile.LOAD_TRUNCATED_IMAGES = True
# 印刷稿动辄上亿像素（喷绘、展板），放宽阈值但保留一个上限
Image.MAX_IMAGE_PIXELS = 400_000_000
warnings.simplefilter("ignore", DecompressionBombWarning)

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except Exception:  # pragma: no cover
    pass


class ExtractError(Exception):
    pass


def _render_pdf_like(path: str, max_pages: int):
    try:
        doc = pymupdf.open(path)
    except Exception as e:
        raise ExtractError(f"open: {e}") from e
    try:
        if doc.needs_pass:
            raise ExtractError("encrypted")
        n = doc.page_count
        out = []
        for i in range(min(n, max_pages)):
            page = doc.load_page(i)
            pix = page.get_pixmap(dpi=config.RENDER_DPI)
            if pix.width == 0 or pix.height == 0:
                continue
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            out.append((img, i, n))
        if not out:
            raise ExtractError("empty render")
        return out
    finally:
        doc.close()


def _to_rgb(im: Image.Image) -> Image.Image:
    """带透明的图（logo/线稿）合成到白底，避免透明区域变黑。"""
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[-1])
        return bg
    if im.mode != "RGB":
        im = im.convert("RGB")
    return im


def _load_image(path: str):
    try:
        im = Image.open(path)
        im.load()
    except Exception as e:
        raise ExtractError(f"pil: {e}") from e
    return [(_to_rgb(im), 0, 1)]


def _load_psd(path: str, size: int):
    from psd_tools import PSDImage
    if size > config.PSD_MAX_BYTES:
        raise ExtractError("too_big")
    try:
        psd = PSDImage.open(path)
    except Exception as e:
        raise ExtractError(f"psd: {e}") from e
    img = None
    try:
        if psd.has_thumbnail():
            img = psd.thumbnail()
    except Exception:
        img = None
    if img is None:
        if psd.width * psd.height > config.PSD_MAX_PIXELS:
            raise ExtractError("too_large_pixels")
        try:
            img = psd.composite()
        except Exception as e:
            raise ExtractError(f"composite: {e}") from e
    if img is None:
        raise ExtractError("no_image")
    return [(_to_rgb(img), 0, 1)]


def extract(path: str, ext: str, size: int):
    """返回 [(PIL.Image, page_no, total_pages), ...]"""
    ext = ext.lower()
    if ext in config.IMG_EXTS:
        return _load_image(path)
    if ext in config.PDF_EXTS or ext in config.AI_EXTS:
        return _render_pdf_like(path, config.MAX_PAGES)
    if ext in config.PSD_EXTS:
        return _load_psd(path, size)
    raise ExtractError(f"unsupported:{ext}")
