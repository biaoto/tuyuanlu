"""下载 DINOv2-small 的 ONNX 模型到 models/。

    python tools/fetch_model.py
"""
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
BASE = "https://huggingface.co/Xenova/dinov2-small/resolve/main"
FILES = [
    ("onnx/model.onnx", "dinov2-small.onnx"),
    ("config.json", "config.json"),
    ("preprocessor_config.json", "preprocessor_config.json"),
]


def download(url, target: Path):
    def hook(blocks, block_size, total):
        if total <= 0:
            return
        got = blocks * block_size
        pct = min(100, got * 100 // total)
        sys.stdout.write(f"\r  {target.name}  {pct:3d}%  {got/1e6:.1f}/{total/1e6:.1f} MB")
        sys.stdout.flush()

    urllib.request.urlretrieve(url, target, reporthook=hook)
    sys.stdout.write("\n")


def main():
    MODELS.mkdir(parents=True, exist_ok=True)
    for remote, local in FILES:
        target = MODELS / local
        if target.exists() and target.stat().st_size > 1024:
            print(f"  {local} 已存在，跳过")
            continue
        print(f"下载 {remote}")
        try:
            download(f"{BASE}/{remote}", target)
        except Exception as e:  # noqa: BLE001
            print(f"  失败：{e}")
            print("  可手动下载放到 models/ 目录：")
            print(f"  {BASE}/{remote}")
            return 1
    print(f"完成，模型在 {MODELS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
