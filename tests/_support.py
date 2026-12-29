"""测试引导：无需安装包即可 ``import hanhua``（把 ``src`` 加入 sys.path）。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
EXAMPLES = ROOT / "examples"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

__all__ = ["EXAMPLES", "ROOT", "SRC"]
