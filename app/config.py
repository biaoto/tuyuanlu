"""全局配置与路径。"""
import json
import os
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
# TYL_DATA_DIR 可把配置/日志放到别处（做演示、跑测试时很有用）
DATA = Path(os.environ.get("TYL_DATA_DIR") or (BASE / "data"))
STORAGE_FILE = DATA / "storage.json"  # 记录索引目录

MODELS = BASE / "models"
MODEL_PATH = MODELS / "dinov2-small.onnx"


def _load_index_dir() -> Path:
    try:
        if STORAGE_FILE.exists():
            p = json.loads(STORAGE_FILE.read_text(encoding="utf-8")).get("index_dir")
            if p:
                return Path(p)
    except Exception:
        pass
    return DATA


INDEX_DIR = _load_index_dir()        # 索引文件所在目录（可迁移）
DB_PATH = INDEX_DIR / "index.db"
VEC_PATH = INDEX_DIR / "vectors.f16"
THUMB_DIR = INDEX_DIR / "thumbs"

IMG_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp", ".heic", ".gif"}
PDF_EXTS = {".pdf"}
AI_EXTS = {".ai"}
PSD_EXTS = {".psd", ".psb"}
ALL_EXTS = IMG_EXTS | PDF_EXTS | AI_EXTS | PSD_EXTS

# 渲染参数
RENDER_DPI = 110
MAX_PAGES = 4          # 每个 PDF/AI 最多取前 4 页
CROP = 224             # 模型输入
SHORT_EDGE = 256       # 预处理短边
PSD_MAX_PIXELS = 20_000_000
PSD_MAX_BYTES = 300 * 1024 * 1024

EXCLUDE_DIRS = {"node_modules", "$recycle.bin", "system volume information",
                ".git", "__macosx", "temp", "tmp", "回收站"}


def ensure_dirs() -> None:
    for d in (DATA, MODELS, INDEX_DIR, THUMB_DIR):
        d.mkdir(parents=True, exist_ok=True)


def set_index_dir(new_dir) -> Path:
    """切换索引目录（只改路径，不搬文件）。"""
    global INDEX_DIR, DB_PATH, VEC_PATH, THUMB_DIR
    p = Path(new_dir).resolve()
    p.mkdir(parents=True, exist_ok=True)
    INDEX_DIR = p
    DB_PATH = p / "index.db"
    VEC_PATH = p / "vectors.f16"
    THUMB_DIR = p / "thumbs"
    THUMB_DIR.mkdir(parents=True, exist_ok=True)
    STORAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STORAGE_FILE.write_text(json.dumps({"index_dir": str(p)}, ensure_ascii=False, indent=2),
                            encoding="utf-8")
    return p
