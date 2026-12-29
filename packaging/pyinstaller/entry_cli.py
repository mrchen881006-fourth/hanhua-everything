"""PyInstaller 命令行入口（构建用，不随 wheel 分发）。

等价于安装后的 ``hanhua`` console script / ``python -m hanhua``。
"""

from __future__ import annotations

from hanhua.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
