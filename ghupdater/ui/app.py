"""主窗口：侧栏导航 + 页面容器 + 后台任务调度。"""
from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from typing import Any, Callable

from .. import config as cfgmod
from . import theme
from .widgets import UpdateBadge, draw_round_rect


def assets_dir() -> Path:
    """源码运行与 PyInstaller 打包后都能找到 assets。"""
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        return base / "assets"
    return Path(__file__).resolve().parent.parent.parent / "assets"


ASSETS = assets_dir()


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        # 先把窗口藏起来：构建界面要几十毫秒到几百毫秒，直接显示会先露一帧白底
        self.withdraw()
        self.cfg = cfgmod.load_config()
        self.p = theme.get(self.cfg.get("theme", "dark"))
        self.events: queue.Queue = queue.Queue()
        self.pages: dict[str, tk.Frame] = {}
        self.nav_items: dict[str, dict] = {}
        self.current_page = "library"
        self._bg_threads: list[threading.Thread] = []

        self.title(cfgmod.APP_TITLE)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = min(int(self.cfg["window"].get("w", 1180)), int(sw * 0.84))
        h = min(int(self.cfg["window"].get("h", 760)), int(sh * 0.84))
        x = max(0, (sw - w) // 2)
        y = max(0, int((sh - h) * 0.42))
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.minsize(980, 620)
        self.configure(bg=self.p["bg"])
        self._set_icon()
        self._build_shell()
        # 界面全部画好再露脸，避免启动时先闪一帧白色
        self.update_idletasks()
        self.deiconify()
        self.after(120, self._set_dark_titlebar)
        self.after(80, self._drain)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._watch_job = None
        self._closing = False
        self.after(2000, self._start_watch_timer)

    # ---------- 特别关注定时检测 ----------
    def _start_watch_timer(self) -> None:
        """按设置的小时数，安排下一次特别关注检查。"""
        try:
            hours = float(self.cfg.get("watch_interval_hours") or 3)
        except (TypeError, ValueError):
            hours = 3.0
        hours = max(0.25, min(hours, 24 * 7))
        ms = int(hours * 3600 * 1000)
        if self._watch_job:
            try:
                self.after_cancel(self._watch_job)
            except (tk.TclError, ValueError):
                pass
        self._watch_job = self.after(ms, self._watch_tick)

    def _watch_tick(self) -> None:
        self._watch_job = None
        try:
            if self.cfg.get("watched"):
                self.library.check_watched(silent=True)
        except Exception:  # noqa: BLE001
            pass
        finally:
            self._start_watch_timer()

    # ---------- 右下角更新提醒 ----------
    def is_minimized(self) -> bool:
        try:
            return self.state() == "iconic" or not self.winfo_viewable()
        except tk.TclError:
            return False

    def show_update_notify(self, names: list[str]) -> None:
        """最小化/不可见时，用右下角浮窗提醒有更新。"""
        try:
            old = getattr(self, "_notify", None)
            if old is not None and old.winfo_exists():
                old.close()
        except tk.TclError:
            pass
        try:
            from .widgets import UpdateNotify
            self._notify = UpdateNotify(self, names, self.p)
        except tk.TclError:
            self._notify = None

    def open_from_notify(self) -> None:
        """从提醒浮窗回到主窗口，落在软件库页。"""
        try:
            self.deiconify()
            self.state("normal")
            self.show_page("library")
            self.lift()
            self.focus_force()
        except tk.TclError:
            pass

    def _set_dark_titlebar(self) -> None:
        """让系统标题栏跟随深色主题（Windows 10 1809+ / Windows 11）。"""
        if self.p.get("name") != "dark":
            return
        try:
            import ctypes

            hwnd = ctypes.windll.user32.GetAncestor(self.winfo_id(), 2)  # GA_ROOT
            if not hwnd:
                return
            on = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(on), 4)
            # Win11：直接指定标题栏与文字颜色，避免只改"深色模式"在某些主题下无效
            caption = ctypes.c_int(0x001C1816)   # #16181C -> COLORREF(BGR)
            text = ctypes.c_int(0x00EDEAE8)      # #E8EAED
            border = ctypes.c_int(0x00372F2A)
            for attr, val in ((35, caption), (36, text), (34, border)):
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), 4)
            # 触发非客户区重绘
            ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0004 | 0x0020)
        except Exception:  # noqa: BLE001
            pass

    # ---------- 外观 ----------
    def _set_icon(self) -> None:
        ico = ASSETS / "icon.ico"
        if ico.exists():
            try:
                self.iconbitmap(str(ico))
            except tk.TclError:
                pass

    def _build_shell(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()

        self.content = tk.Frame(self, bg=self.p["bg"])
        self.content.grid(row=0, column=1, sticky="nsew")
        self.content.grid_rowconfigure(1, weight=1)
        self.content.grid_columnconfigure(0, weight=1)

        from .page_library import LibraryPage
        from .page_settings import SettingsPage
        from .page_about import AboutPage

        self.library = LibraryPage(self.content, self)
        self.settings = SettingsPage(self.content, self)
        self.about = AboutPage(self.content, self)
        for key, page in (("library", self.library), ("settings", self.settings), ("about", self.about)):
            page.grid(row=0, column=0, rowspan=2, sticky="nsew")
            self.pages[key] = page
        self.show_page("library")

    def _build_sidebar(self) -> None:
        p = self.p
        side = tk.Frame(self, bg=p["sidebar"], width=196)
        side.grid(row=0, column=0, sticky="ns")
        side.grid_propagate(False)
        side.pack_propagate(False)

        brand = tk.Frame(side, bg=p["sidebar"])
        brand.pack(fill="x", padx=18, pady=(20, 26))
        logo = tk.Canvas(brand, width=30, height=30, bg=p["sidebar"], highlightthickness=0, bd=0)
        logo.pack(side="left")
        draw_round_rect(logo, 1, 1, 29, 29, 9, fill=p["accent_soft"], outline=p["accent_soft"])
        logo.create_line(15, 8, 15, 19, fill=p["accent"], width=2)
        logo.create_line(10, 15, 15, 20, 20, 15, fill=p["accent"], width=2, joinstyle="round", smooth=True)
        logo.create_line(9, 22, 21, 22, fill=p["accent"], width=2)

        titles = tk.Frame(brand, bg=p["sidebar"])
        titles.pack(side="left", padx=(10, 0))
        tk.Label(titles, text="GitHub 软件管家", bg=p["sidebar"], fg=p["text"],
                 font=theme.font(10, True)).pack(anchor="w")
        tk.Label(titles, text="更新 · 安装 · 回滚", bg=p["sidebar"], fg=p["text_dim"],
                 font=theme.font(7)).pack(anchor="w")

        nav = tk.Frame(side, bg=p["sidebar"])
        nav.pack(fill="x", padx=12)
        for key, label, icon in (
            ("library", "软件库", "grid"),
            ("settings", "设置", "gear"),
            ("about", "关于", "info"),
        ):
            self.nav_items[key] = self._nav_item(nav, key, label, icon)

        foot = tk.Frame(side, bg=p["sidebar"])
        foot.pack(side="bottom", fill="x", padx=18, pady=16)
        row = tk.Frame(foot, bg=p["sidebar"])
        row.pack(anchor="w")
        dot = tk.Canvas(row, width=8, height=8, bg=p["sidebar"], highlightthickness=0, bd=0)
        dot.pack(side="left")
        dot.create_oval(1, 1, 7, 7, fill=p["accent"], outline=p["accent"])
        self.net_label = tk.Label(row, text="已连接 GitHub", bg=p["sidebar"], fg=p["text_dim"],
                                  font=theme.font(8))
        self.net_label.pack(side="left", padx=(6, 0))
        tk.Label(foot, text=f"v{cfgmod.APP_VERSION}", bg=p["sidebar"], fg=p["text_dim"],
                 font=theme.font(7)).pack(anchor="w", pady=(6, 0))

    def _nav_item(self, parent: tk.Frame, key: str, label: str, icon: str) -> dict:
        p = self.p
        wrap = tk.Frame(parent, bg=p["sidebar"], height=38)
        wrap.pack(fill="x", pady=2)
        wrap.pack_propagate(False)
        bar = tk.Frame(wrap, bg=p["sidebar"], width=3)
        bar.pack(side="left", fill="y")
        inner = tk.Frame(wrap, bg=p["sidebar"])
        inner.pack(side="left", fill="both", expand=True)

        cv = tk.Canvas(inner, width=18, height=18, bg=p["sidebar"], highlightthickness=0, bd=0)
        cv.pack(side="left", padx=(10, 8))
        text = tk.Label(inner, text=label, bg=p["sidebar"], fg=p["text_muted"], font=theme.font(10))
        text.pack(side="left")

        badge = UpdateBadge(inner, p["sidebar"], p) if key == "library" else None
        if badge is not None:
            badge.pack(side="right", padx=(0, 10))

        holder = {"bar": bar, "inner": inner, "icon": cv, "text": text, "key": key, "kind": icon,
                  "badge": badge}

        def enter(_e, h=holder):
            if h["key"] != self.current_page:
                h["inner"].configure(bg=self.p["card_hover"])
                h["text"].configure(bg=self.p["card_hover"])
                h["icon"].configure(bg=self.p["card_hover"])

        def leave(_e, h=holder):
            if h["key"] != self.current_page:
                h["inner"].configure(bg=self.p["sidebar"])
                h["text"].configure(bg=self.p["sidebar"])
                h["icon"].configure(bg=self.p["sidebar"])

        def click(_e, k=key):
            self.show_page(k)

        for w in (wrap, inner, cv, text):
            w.bind("<Button-1>", click)
            w.bind("<Enter>", enter)
            w.bind("<Leave>", leave)
        self._paint_nav_icon(cv, icon, p["text_muted"])
        return holder

    def _paint_nav_icon(self, cv: tk.Canvas, kind: str, color: str) -> None:
        cv.delete("all")
        if kind == "grid":
            for i in range(2):
                for j in range(2):
                    cv.create_rectangle(3 + i * 7, 3 + j * 7, 8 + i * 7, 8 + j * 7,
                                        outline=color, fill="")
        elif kind == "gear":
            cv.create_oval(5, 5, 13, 13, outline=color, width=1.5)
            cv.create_oval(8, 8, 10, 10, outline=color, fill=color)
            for ang in (0, 90, 180, 270):
                if ang == 0:
                    cv.create_line(9, 1, 9, 4, fill=color)
                    cv.create_line(9, 14, 9, 17, fill=color)
                else:
                    cv.create_line(1, 9, 4, 9, fill=color)
                    cv.create_line(14, 9, 17, 9, fill=color)
        else:
            cv.create_oval(3, 3, 15, 15, outline=color)
            cv.create_text(9, 9, text="i", fill=color, font=theme.font(7, True))

    def show_page(self, key: str) -> None:
        self.current_page = key
        self.pages[key].tkraise()
        for k, h in self.nav_items.items():
            active = k == key
            h["bar"].configure(bg=self.p["accent"] if active else self.p["sidebar"])
            bg = self.p["card_hover"] if active else self.p["sidebar"]
            h["inner"].configure(bg=bg)
            h["icon"].configure(bg=bg)
            h["text"].configure(bg=bg, fg=self.p["text"] if active else self.p["text_muted"])
            self._paint_nav_icon(h["icon"], h.get("kind", "grid"),
                                 self.p["accent"] if active else self.p["text_muted"])

    def set_update_badge(self, n: int) -> None:
        """侧栏「软件库」旁显示可更新数量，0 则隐藏。"""
        h = self.nav_items.get("library")
        if h and h.get("badge") is not None:
            badge = h["badge"]
            badge.set_count(n)
            if n > 0 and not badge.winfo_ismapped():
                badge.pack(side="right", padx=(0, 10))

    # ---------- 主题 ----------
    def apply_theme(self, name: str) -> None:
        self.cfg["theme"] = name
        cfgmod.save_config(self.cfg)
        # 主题切换需要重建控件，简单起见提示重启更稳；这里做轻量重建
        for child in list(self.winfo_children()):
            child.destroy()
        self.p = theme.get(name)
        self.configure(bg=self.p["bg"])
        self.pages = {}
        self.nav_items = {}
        self._build_shell()

    # ---------- 后台任务 ----------
    def run_bg(self, fn: Callable[[], Any], on_done: Callable[[Any], None] | None = None) -> None:
        def worker():
            try:
                result = fn()
                self.events.put(("done", {"fn": on_done, "result": result, "error": None}))
            except Exception as e:  # noqa: BLE001
                self.events.put(("done", {"fn": on_done, "result": None, "error": e}))

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        self._bg_threads.append(t)

    def post(self, kind: str, **data) -> None:
        self.events.put((kind, data))

    def _drain(self) -> None:
        try:
            while True:
                kind, data = self.events.get_nowait()
                if kind == "done":
                    if data["error"] is not None and data["fn"] is None:
                        self.library.toast(f"出错：{data['error']}", "error")
                    elif data["fn"]:
                        try:
                            data["fn"](data["result"] if data["error"] is None else data["error"])
                        except Exception as e:  # noqa: BLE001
                            print("callback error", e)
                elif kind == "state":
                    self.library.update_app_state(**data)
                elif kind == "toast":
                    self.library.toast(data.get("msg", ""), data.get("level", "info"))
                elif kind == "progress":
                    self.library.set_progress(**data)
        except queue.Empty:
            pass
        try:
            self._drain_job = self.after(80, self._drain)
        except tk.TclError:
            self._drain_job = None

    def destroy(self) -> None:
        # 退出时撤掉定时回调，避免 after 脚本在半销毁状态下报 invalid command name
        for attr in ("_drain_job", "_watch_job"):
            job = getattr(self, attr, None)
            if job:
                try:
                    self.after_cancel(job)
                except (tk.TclError, ValueError):
                    pass
                setattr(self, attr, None)
        super().destroy()

    def _on_close(self) -> None:
        if not self._closing:
            action = self.cfg.get("close_action", "ask")
            if action == "ask":
                from .dialogs import CloseConfirmDialog
                CloseConfirmDialog(self)
                return
            if action == "minimize":
                self.iconify()
                return
        try:
            self.cfg["window"] = {"w": self.winfo_width(), "h": self.winfo_height()}
            cfgmod.save_config(self.cfg)
        except tk.TclError:
            pass
        self.destroy()

    def quit_app(self) -> None:
        """真的退出（关窗确认框里点「退出程序」走这里）。"""
        self._closing = True
        self._on_close()