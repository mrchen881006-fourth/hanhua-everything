#!/usr/bin/env python3
"""生成 docs/images/support-card.png（汉化一切通用自愿支持卡片）。

这是**构建素材脚本**，不是运行时依赖：需要 Pillow 与 Windows 自带微软雅黑字体。
产品运行（CLI/GUI/便携包）完全不需要 Pillow。二维码来自 docs/images/tron-support-qr.png
（内容为下方支持地址）；卡片上的文字地址为准，转账前请逐字符核对。

用法（仓库根目录）::

    python scripts/build_support_card.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
IMAGES = ROOT / "docs" / "images"
QR_PATH = IMAGES / "tron-support-qr.png"
OUT_PATH = IMAGES / "support-card.png"

ADDRESS = "TVi9di5dPQZQySo37uLqEpRuABu13Cia2Ww"
W, H = 880, 1120

FONT_REGULAR = Path(r"C:\Windows\Fonts\msyh.ttc")
FONT_BOLD = Path(r"C:\Windows\Fonts\msyhbd.ttc")


def _font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    if not path.exists():
        raise SystemExit(f"找不到字体 {path}；请在有微软雅黑字体的 Windows 上运行，或自行替换字体路径。")
    return ImageFont.truetype(str(path), size=size)


def build() -> Path:
    qr = Image.open(QR_PATH).convert("RGB")
    image = Image.new("RGB", (W, H), "#F1F5F8")
    draw = ImageDraw.Draw(image)

    # 圆角白卡片
    draw.rounded_rectangle((38, 34, W - 38, H - 34), radius=38, fill="#FFFFFF", outline="#D8E0E6", width=2)

    title = _font(FONT_BOLD, 58)
    subtitle = _font(FONT_REGULAR, 27)
    address_font = _font(FONT_BOLD, 31)
    strong = _font(FONT_BOLD, 27)
    body = _font(FONT_REGULAR, 25)
    small = _font(FONT_REGULAR, 22)

    def center(text: str, y: int, font: ImageFont.FreeTypeFont, fill: str) -> None:
        draw.text((W // 2, y), text, font=font, fill=fill, anchor="mm")

    center("汉化一切 · 自愿支持", 118, title, "#14212B")
    center("Hanhua Everything · 10 USDT · TRON (TRC-20)", 190, subtitle, "#0E7490")

    # 二维码（保留白边）
    qr_size = 430
    qr_resized = qr.resize((qr_size, qr_size), Image.Resampling.NEAREST)
    qr_x = (W - qr_size) // 2
    qr_y = 238
    image.paste(qr_resized, (qr_x, qr_y))

    center("支持地址", 712, body, "#64748B")
    center(ADDRESS, 760, address_font, "#14212B")
    center("先确认网络为 TRON（TRC-20）", 836, strong, "#9A5B13")
    center("自愿支持，不购买功能、不影响使用", 886, body, "#51616D")
    center("不付费也完全可用 · 非购买 · 不退款", 928, body, "#51616D")
    center("请以文字地址为准，转账前逐字符核对", 1002, small, "#64748B")
    center("汉化一切 / Hanhua Everything · GPL-3.0-only · 开源免费", 1044, small, "#64748B")

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    image.save(OUT_PATH, "PNG", optimize=True)
    return OUT_PATH


if __name__ == "__main__":
    path = build()
    print(f"已生成：{path}（{path.stat().st_size} 字节）")
