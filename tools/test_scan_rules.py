"""排除规则 + 扫描登记的最小验证。"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.scanner import _match, walk_roots  # noqa: E402

TMP = os.path.join(tempfile.gettempdir(), "tyl_scan_test")


def build():
    import shutil
    shutil.rmtree(TMP, ignore_errors=True)
    os.makedirs(os.path.join(TMP, "keep"), exist_ok=True)
    os.makedirs(os.path.join(TMP, "node_modules", "pkg"), exist_ok=True)
    for p in ("keep/a.jpg", "keep/b.pdf", "keep/c.txt",
              "node_modules/pkg/d.jpg", "skip.tmp"):
        with open(os.path.join(TMP, p), "w") as f:
            f.write("x")


def main():
    build()
    seen = []
    n = walk_roots([TMP], ["node_modules", "*.tmp"],
                   lambda full, ext, st: seen.append(os.path.relpath(full, TMP)))
    print("登记文件:", sorted(seen))
    print("计数:", n)

    ok = (n == 2
          and any(p.endswith("a.jpg") for p in seen)
          and any(p.endswith("b.pdf") for p in seen)
          and not any("node_modules" in p for p in seen)
          and not any(p.endswith(".tmp") for p in seen)
          and not any(p.endswith(".txt") for p in seen))
    print("规则匹配:", _match("node_modules", ["node_modules"]),
          _match("X.TMP", ["*.tmp"]), _match("keep", ["node_modules"]))
    print("结果:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
