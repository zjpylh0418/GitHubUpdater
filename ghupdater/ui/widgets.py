"""自绘控件：圆角按钮、状态标签、图标、卡片、滚动容器、输入框。"""
from __future__ import annotations

import tkinter as tk
from typing import Callable

from . import theme


def round_rect_points(x1, y1, x2, y2, r):
    r = min(r, (x2 - x1) / 2, (y2 - y1) / 2)
    return [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]


def draw_round_rect(canvas: tk.Canvas, x1, y1, x2, y2, r=8, **kw):
    return canvas.create_polygon(round_rect_points(x1, y1, x2, y2, r), smooth=True, **kw)


class CheckBox(tk.Frame):
    """自绘勾选框。

    系统 Checkbutton 的勾永远画成黑色，深色背景上等于看不见，
    所以这里自己画：选中时填主色，勾用与底色反差的颜色。
    """

    SIZE = 18

    def __init__(self, master, variable: tk.BooleanVar, palette: dict, parent_bg: str,
                 text: str = "", command: Callable[[], None] | None = None,
                 font_size: int = 9, disabled: bool = False, fg: str | None = None):
        super().__init__(master, bg=parent_bg)
        self.var = variable
        self.p = palette
        self.bg = parent_bg
        self.command = command
        self.disabled = disabled
        s = self.SIZE
        self.cv = tk.Canvas(self, width=s, height=s, bg=parent_bg, bd=0,
                            highlightthickness=0,
                            cursor="arrow" if disabled else "hand2")
        self.cv.pack(side="left")
        self.lbl = None
        if text:
            self.lbl = tk.Label(self, text=text, bg=parent_bg,
                                fg=fg or (self.p["text_muted"] if disabled else self.p["text"]),
                                font=theme.font(font_size),
                                cursor="arrow" if disabled else "hand2")
            self.lbl.pack(side="left", padx=(8, 0))
        for w in ([self.cv, self.lbl] if self.lbl is not None else [self.cv]):
            w.bind("<Button-1>", self._toggle)
        self._draw()

    def _draw(self) -> None:
        c, p, s = self.cv, self.p, self.SIZE
        c.delete("all")
        on = bool(self.var.get())
        if on:
            fill = p["accent"] if not self.disabled else p["text_dim"]
            draw_round_rect(c, 1, 1, s - 1, s - 1, r=4, fill=fill, outline=fill)
            # 勾的颜色要与填充底色反差：亮绿底配深色勾
            c.create_line(4.5, s * 0.53, s * 0.45, s - 5.5, s - 4, 5,
                          fill="#10161A" if not self.disabled else "#1A1E22",
                          width=2, capstyle="round", joinstyle="round")
        else:
            outline = p["text_dim"] if self.disabled else p["text_muted"]
            draw_round_rect(c, 1, 1, s - 1, s - 1, r=4, fill=self.bg,
                            outline=outline, width=1)

    def _toggle(self, _e=None) -> None:
        if self.disabled:
            return
        self.var.set(not self.var.get())
        self._draw()
        if self.command:
            self.command()


class UpdateNotify(tk.Toplevel):
    """屏幕右下角的更新提醒（主窗口最小化时用）。

    无边框、置顶、不占任务栏，几秒后自动消失；点一下回到主窗口。
    """

    def __init__(self, app, names: list[str], palette: dict, seconds: int = 6):
        super().__init__(app)
        self.app = app
        self.p = palette
        self._closed = False
        try:
            self.overrideredirect(True)
            self.attributes("-topmost", True)
        except tk.TclError:
            pass

        w, h = 386, 106
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        # 贴着工作区右下角，留出任务栏位置
        self._x = sw - w - 18
        self._y = sh - h - 56
        self.geometry(f"{w}x{h}+{self._x}+{self._y}")

        cv = tk.Canvas(self, width=w, height=h, bg=palette["bg"], highlightthickness=0, bd=0)
        cv.pack()
        self.cv = cv
        draw_round_rect(cv, 1, 1, w - 1, h - 1, 12, fill=palette["card"],
                        outline=palette["border"], tags="open")
        # 左侧圆角图标：绿色提示
        draw_round_rect(cv, 18, 30, 62, 74, 10, fill=palette["accent"], outline="", tags="open")
        cv.create_text(40, 52, text="↑", fill="#0B2018", font=theme.font(15, True), tags="open")

        n = len(names)
        title = f"{n} 个特别关注的软件有新版本" if n else "有软件可以更新"
        cv.create_text(78, 32, text=title, anchor="w", fill=palette["text"],
                       font=theme.font(11, True), tags="open")
        detail = "、".join(names[:2]) + ("…" if n > 2 else "")
        cv.create_text(78, 56, text=detail, anchor="w", fill=palette["text_muted"],
                       font=theme.font(9), tags="open")
        cv.create_text(78, 78, text="点击打开 GitHub 软件管家", anchor="w",
                       fill=palette["text_dim"], font=theme.font(8), tags="open")
        # 关闭按钮（单独绑，不被 open 覆盖）
        cv.create_text(w - 22, 20, text="×", fill=palette["text_dim"], font=theme.font(11),
                       tags="shut")
        cv.tag_bind("open", "<Button-1>", lambda _e: self._open())
        cv.tag_bind("shut", "<Button-1>", lambda _e: self.close())
        cv.configure(cursor="hand2")

        self._job = self.after(seconds * 1000, self.close)
        try:
            self.lift()
        except tk.TclError:
            pass

    def _open(self) -> None:
        self.close()
        self.app.open_from_notify()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.after_cancel(self._job)
        except (tk.TclError, ValueError):
            pass
        try:
            self.destroy()
        except tk.TclError:
            pass


class RoundedButton(tk.Canvas):
    """圆角按钮，支持 hover / disabled / 危险色。"""

    def __init__(self, master, text: str, command: Callable[[], None] | None = None,
                 width: int = 84, height: int = 30, palette: dict | None = None,
                 kind: str = "ghost", parent_bg: str | None = None,
                 font_size: int = 9, bold: bool = False, radius: int = 8):
        self.p = palette or theme.DARK
        pbg = parent_bg or self.p["card"]
        super().__init__(master, width=width, height=height, bg=pbg,
                         highlightthickness=0, bd=0, takefocus=0)
        self._cmd = command
        self._bw, self._bh, self._r = width, height, radius
        self._kind = kind
        self._enabled = True
        self._font = theme.font(font_size, bold)
        self._parent_bg = pbg

        self.fill, self.fg, self.hover_fill, self.outline = self._colors(kind)
        self._shape = draw_round_rect(self, 1, 1, width - 1, height - 1, radius,
                                      fill=self.fill, outline=self.outline)
        self._label = self.create_text(width / 2, height / 2, text=text, fill=self.fg,
                                       font=self._font)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        self.configure(cursor="hand2")

    def _colors(self, kind: str):
        p = self.p
        if kind == "primary":
            return p["accent"], "#0B2018" if p["name"] == "dark" else "#FFFFFF", p["accent"], p["accent"]
        if kind == "secondary":
            return p["blue"], "#FFFFFF", p["blue"], p["blue"]
        if kind == "danger":
            return p["red_soft"], p["red"], p["red"], p["red"]
        if kind == "solid-danger":
            return p["red"], "#FFFFFF", p["red"], p["red"]
        return "transparent" if False else p["card_hover"], p["text_muted"], p["border"], p["border"]

    def _on_enter(self, _e):
        if self._enabled:
            self.itemconfig(self._shape, fill=self.hover_fill)

    def _on_leave(self, _e):
        if self._enabled:
            self.itemconfig(self._shape, fill=self.fill)

    def _on_click(self, _e):
        if self._enabled and self._cmd:
            self._cmd()

    def set_text(self, text: str) -> None:
        self.itemconfig(self._label, text=text)

    def set_width(self, width: int) -> None:
        """改按钮宽度（文字长短不同时用）。"""
        if width == self._bw:
            return
        self._bw = width
        self.configure(width=width)
        self.coords(self._shape, *round_rect_points(1, 1, width - 1, self._bh - 1, self._r))
        self.coords(self._label, width / 2, self._bh / 2)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self.itemconfig(self._label, fill=self.fg if enabled else self.p["text_dim"])
        self.configure(cursor="hand2" if enabled else "")


class UpdateBadge(tk.Canvas):
    """导航项右侧的红色更新角标，数量为 0 时隐藏。"""

    def __init__(self, master, parent_bg: str, palette: dict | None = None):
        self.p = palette or theme.DARK
        super().__init__(master, width=18, height=17, bg=parent_bg,
                         highlightthickness=0, bd=0)
        self._parent_bg = parent_bg

    def set_count(self, n: int) -> None:
        self.delete("all")
        if n <= 0:
            self.pack_forget()
            return
        text = str(n) if n < 100 else "99+"
        w = max(17, theme.measure(text, theme.font(7, True)) + 12)
        self.configure(width=w)
        self.create_oval(1, 1, w - 1, 16, fill=self.p["red"], outline=self.p["red"])
        self.create_text(w / 2, 8.5, text=text, fill="#FFFFFF", font=theme.font(7, True))


class Pill(tk.Canvas):
    """小状态标签：有更新 / 已是最新 / 未安装。"""

    def __init__(self, master, text: str, fg: str, bg: str, parent_bg: str,
                 height: int = 22, dot: bool = True):
        f = theme.font(8)
        w = theme.measure(text, f) + (26 if dot else 16)
        super().__init__(master, width=w, height=height, bg=parent_bg,
                         highlightthickness=0, bd=0)
        draw_round_rect(self, 1, 1, w - 1, height - 1, height / 2, fill=bg, outline=bg)
        x = 11 if dot else 8
        if dot:
            self.create_oval(9, height / 2 - 2, 13, height / 2 + 2, fill=fg, outline=fg)
        self.create_text(x + (6 if dot else 0), height / 2, anchor="w", text=text, fill=fg, font=f)


class IconBadge(tk.Canvas):
    """软件首字母图标，颜色按名字散列。"""

    COLORS = [
        ("#2B3A55", "#7FB0FF"), ("#25402F", "#6EE7A8"), ("#3B2E44", "#C39BFF"),
        ("#402E22", "#FFB077"), ("#1F3A3C", "#5FD8D2"), ("#3A2630", "#FF9BB2"),
    ]

    def __init__(self, master, name: str, size: int = 40, parent_bg: str = "#1E2126", light: bool = False):
        super().__init__(master, width=size, height=size, bg=parent_bg,
                         highlightthickness=0, bd=0)
        idx = sum(ord(c) for c in (name or "?")) % len(self.COLORS)
        bg, fg = self.COLORS[idx]
        if light:
            bg = "#EEF1F5"
        draw_round_rect(self, 1, 1, size - 1, size - 1, size * 0.26, fill=bg, outline=bg)
        ch = (name or "?").strip()[:1].upper()
        self.create_text(size / 2, size / 2 + 1, text=ch, fill=fg,
                         font=theme.font(int(size * 0.42), True))


class Card(tk.Frame):
    """带 1px 描边的卡片容器。"""

    def __init__(self, master, palette: dict, **kw):
        super().__init__(master, bg=palette["card"], highlightthickness=1,
                         highlightbackground=palette["border"], highlightcolor=palette["border"],
                         bd=0, **kw)


class ScrollFrame(tk.Frame):
    """可滚动容器：内部放 self.inner。

    滚轮事件全局只绑一次，再分发给指针所在的那个容器，
    这样页面上同时存在多个滚动区域时不会互相抢绑定。
    """

    _registry: list = []
    _wheel_bound = False

    def __init__(self, master, palette: dict, bg: str | None = None):
        bg = bg or palette["bg"]
        self.palette = palette
        super().__init__(master, bg=bg, highlightthickness=0, bd=0)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.bar = tk.Canvas(self, width=8, bg=bg, highlightthickness=0, bd=0)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window(0, 0, anchor="nw", window=self.inner)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.bar.pack(side="right", fill="y")

        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)
        self._thumbs = []
        self._bind_wheel(self)

    def _bind_wheel(self, _w=None):
        if self not in ScrollFrame._registry:
            ScrollFrame._registry.append(self)
        if not ScrollFrame._wheel_bound:
            self.bind_all("<MouseWheel>", ScrollFrame._dispatch, add=False)
            ScrollFrame._wheel_bound = True

    def destroy(self) -> None:
        try:
            ScrollFrame._registry.remove(self)
        except ValueError:
            pass
        super().destroy()

    @classmethod
    def _dispatch(cls, e):
        """找到指针所在的最内层滚动容器，只滚它。"""
        try:
            x, y = e.x_root, e.y_root
        except AttributeError:
            return
        target = None
        for sf in list(cls._registry):
            try:
                if not sf.winfo_exists():
                    continue
                widget = sf.winfo_containing(x, y)
            except (KeyError, tk.TclError):
                continue
            w = widget
            while w is not None:
                if w is sf:
                    target = sf  # 后遍历到的更内层，覆盖前一个
                    break
                w = getattr(w, "master", None)
        if target is not None:
            try:
                if target.inner.winfo_height() <= target.canvas.winfo_height():
                    return  # 内容没超出，滚了只会让列表跳位
                target.canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")
            except tk.TclError:
                pass

    def _on_wheel(self, e):
        ScrollFrame._dispatch(e)

    def _on_inner(self, _e):
        self._update_scrollregion()
        self._sync_width()
        self._draw_bar()

    def _on_canvas(self, e):
        self._update_scrollregion()
        self._sync_width()
        self._draw_bar()

    def _update_scrollregion(self):
        """滚动范围只认 (0,0) 起的实际内容高度，避免内容被顶到下方或被滚出视野。"""
        w = max(self.canvas.winfo_width(), 1)
        h = max(self.inner.winfo_height(), 1)
        self.canvas.configure(scrollregion=(0, 0, w, h))
        if h <= self.canvas.winfo_height():
            # 内容比视口矮：不允许滚动，也不留下偏移
            self.canvas.yview_moveto(0)

    def _sync_width(self):
        self.canvas.itemconfig(self._win, width=self.canvas.winfo_width())

    def _draw_bar(self):
        self.bar.delete("all")
        h = self.canvas.winfo_height()
        total = max(self.inner.winfo_height(), 1)
        if total <= h or h <= 1:
            return
        first, last = self.canvas.yview()
        top = first * h
        bottom = last * h
        draw_round_rect(self.bar, 2, top, 6, max(bottom, top + 16), 2,
                        fill=self.p_scroll(), outline=self.p_scroll())

    def p_scroll(self):
        return self.palette.get("scroll", "#333A44")

    def scroll_to_top(self):
        self.canvas.yview_moveto(0)


class Entry(tk.Frame):
    """带边框的输入框外壳。"""

    def __init__(self, master, palette: dict, placeholder: str = "", width: int = 30,
                 show: str | None = None, parent_bg: str | None = None):
        pbg = parent_bg or palette["bg"]
        super().__init__(master, bg=palette["input"], highlightthickness=1,
                         highlightbackground=palette["border"], highlightcolor=palette["border"])
        self.p = palette
        self.var = tk.StringVar()
        self.entry = tk.Entry(self, textvariable=self.var, bg=palette["input"], fg=palette["text"],
                              insertbackground=palette["text"], relief="flat", bd=0,
                              highlightthickness=0, font=theme.font(10),
                              width=width, show=show or "")
        self.entry.pack(fill="x", padx=10, pady=8)
        self._ph = placeholder
        self._show_placeholder()
        self.entry.bind("<FocusIn>", self._focus_in)
        self.entry.bind("<FocusOut>", self._focus_out)

    def _show_placeholder(self):
        if self._ph and not self.var.get():
            self.entry.configure(fg=self.p["text_dim"])
            self.var.set(self._ph)
            self._is_ph = True

    def _focus_in(self, _e):
        if getattr(self, "_is_ph", False):
            self.var.set("")
            self.entry.configure(fg=self.p["text"])
            self._is_ph = False
        self.configure(highlightbackground=self.p["accent"])

    def _focus_out(self, _e):
        self.configure(highlightbackground=self.p["border"])
        if not self.var.get():
            self._show_placeholder()

    def get(self) -> str:
        return "" if getattr(self, "_is_ph", False) else self.var.get().strip()

    def set(self, v: str) -> None:
        self._is_ph = False
        self.var.set(v)
        self.entry.configure(fg=self.p["text"])