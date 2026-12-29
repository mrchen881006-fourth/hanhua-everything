"""PyInstaller 窗口程序入口（构建用，不随 wheel 分发）。

等价于安装后的 ``hanhua-gui`` console script / ``python -m hanhua.gui``。
窗口程序没有控制台；自检请用 ``hanhua-gui.exe --self-check --self-check-output <json>``。
"""

from __future__ import annotations

from hanhua.gui import main

if __name__ == "__main__":
    raise SystemExit(main())
