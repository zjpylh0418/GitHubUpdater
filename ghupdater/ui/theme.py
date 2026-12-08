"""配色与字体。深浅两套主题，控件统一从这里取色。"""
from __future__ import annotations

import tkinter.font as tkfont

FONT_FAMILY = "Microsoft YaHei UI"

DARK = {
    "name": "dark",
    "bg": "#16181C",
    "sidebar": "#121418",
    "card": "#1E2126",
    "card_hover": "#242830",
    "border": "#2A2F37",
    "border_soft": "#23272E",
    "text": "#E8EAED",
    "text_muted": "#8B929C",
    "text_dim": "#5E6671",
    "accent": "#3DDC97",
    "accent_soft": "#17362B",
    "blue": "#4C9AFF",
    "blue_soft": "#16283F",
    "orange": "#F5A524",
    "orange_soft": "#3A2C12",
    "red": "#E5484D",
    "red_soft": "#3A1B1D",
    "input": "#1A1D22",
    "scroll": "#333A44",
}

LIGHT = {
    "name": "light",
    "bg": "#FFFFFF",
    "sidebar": "#F7F8FA",
    "card": "#FBFCFD",
    "card_hover": "#F3F5F8",
    "border": "#E6E8EB",
    "border_soft": "#EEF0F3",
    "text": "#1A1D21",
    "text_muted": "#6B7280",
    "text_dim": "#9AA1AC",
    "accent": "#12B886",
    "accent_soft": "#E6F7F1",
    "blue": "#2E7DFF",
    "blue_soft": "#EAF1FF",
    "orange": "#E8890C",
    "orange_soft": "#FDF1E0",
    "red": "#D93B40",
    "red_soft": "#FCEAEB",
    "input": "#F4F6F8",
    "scroll": "#D7DBE0",
}


def get(name: str) -> dict:
    return LIGHT if name == "light" else DARK


def font(size: int = 10, bold: bool = False, family: str = FONT_FAMILY) -> tuple:
    """把设计稿字号换算成 Tk 的像素字号（负数表示像素高度）。

    正数（点）会按系统 DPI 再乘一次缩放系数，在 125% 屏上容易与像素布局
    打架且被位图拉伸；用负数交给系统按物理像素直接渲染，边缘才锐利。
    """
    px = max(9, round(size * 1.5))
    return (family, -px, "bold") if bold else (family, -px)


def measure(text: str, f: tuple) -> int:
    return tkfont.Font(font=f).measure(text)