"""设置页：外观、安装与存储、网络加速、行为。"""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog
from typing import Callable

from .. import config as cfgmod
from . import theme
from .widgets import Entry, RoundedButton, ScrollFrame, draw_round_rect


class Dropdown(tk.Frame):
    """轻量下拉选择，用 Tk 原生 Menu 弹出。"""

    def __init__(self, master, palette: dict, options: list[tuple[str, str]], value: str,
                 on_change: Callable[[str], None], width: int = 190,
                 parent_bg: str | None = None):
        self.p = palette
        super().__init__(master, bg=parent_bg or palette["bg"])
        self.options = options
        self.on_change = on_change
        self.value = value
        self.cv = tk.Canvas(self, width=width, height=32, bg=palette["input"],
                            highlightthickness=1, highlightbackground=palette["border"], bd=0)
        self.cv.pack()
        self.label = self.cv.create_text(12, 16, anchor="w", text=self._label(), fill=palette["text"],
                                         font=theme.font(9))
        self.cv.create_text(width - 14, 16, text="▾", fill=palette["text_muted"], font=theme.font(9))
        for w in (self, self.cv):
            w.bind("<Button-1>", self._popup)
            w.configure(cursor="hand2")

    def _label(self) -> str:
        return next((lab for lab, val in self.options if val == self.value), self.value or "—")

    def _popup(self, _e=None) -> None:
        m = tk.Menu(self, tearoff=0, bg=self.p["card"], fg=self.p["text"],
                    activebackground=self.p["accent_soft"], activeforeground=self.p["text"],
                    bd=0, font=theme.font(9))
        for label, val in self.options:
            m.add_command(label=("✓ " if val == self.value else "   ") + label,
                          command=lambda v=val: self._choose(v))
        try:
            x = self.cv.winfo_rootx()
            y = self.cv.winfo_rooty() + self.cv.winfo_height() + 4
            m.tk_popup(x, y)
        finally:
            m.grab_release()

    def _choose(self, val: str) -> None:
        self.value = val
        self.cv.itemconfig(self.label, text=self._label())
        self.on_change(val)


class Toggle(tk.Canvas):
    """拨动开关。"""

    def __init__(self, master, palette: dict, value: bool, on_change: Callable[[bool], None],
                 parent_bg: str | None = None):
        self.p = palette
        self.value = bool(value)
        self.on_change = on_change
        super().__init__(master, width=42, height=22, bg=parent_bg or palette["bg"],
                         highlightthickness=0, bd=0)
        self.bind("<Button-1>", self._toggle)
        self.configure(cursor="hand2")
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        on = self.value
        bg = self.p["accent"] if on else self.p["border"]
        draw_round_rect(self, 1, 3, 41, 19, 8, fill=bg, outline=bg)
        cx = 32 if on else 10
        self.create_oval(cx - 6, 5, cx + 6, 17, fill="#FFFFFF" if on else self.p["text_muted"],
                         outline="")

    def _toggle(self, _e=None) -> None:
        self.value = not self.value
        self._draw()
        self.on_change(self.value)


class SettingRow(tk.Frame):
    def __init__(self, master, palette: dict, title: str, desc: str = "",
                 control_builder: Callable[[tk.Widget], tk.Widget] | None = None):
        super().__init__(master, bg=palette["card"])
        self.p = palette
        # 右侧控件槽位：先占位，再在其中创建控件，避免父容器错位
        self.slot = tk.Frame(self, bg=palette["card"])
        self.slot.pack(side="right", padx=(12, 0), pady=10)
        left = tk.Frame(self, bg=palette["card"])
        left.pack(side="left", fill="x", expand=True, pady=10)
        tk.Label(left, text=title, bg=palette["card"], fg=palette["text"],
                 font=theme.font(9), anchor="w").pack(anchor="w")
        if desc:
            tk.Label(left, text=desc, bg=palette["card"], fg=palette["text_dim"],
                     font=theme.font(7), anchor="w", justify="left").pack(anchor="w", pady=(3, 0))
        if control_builder is not None:
            control_builder(self.slot).pack()


class Group(tk.Frame):
    def __init__(self, master, palette: dict, title: str, desc: str = ""):
        super().__init__(master, bg=palette["bg"])
        self.p = palette
        tk.Label(self, text=title, bg=palette["bg"], fg=palette["text"],
                 font=theme.font(10, True), anchor="w").pack(fill="x", pady=(0, 2))
        if desc:
            tk.Label(self, text=desc, bg=palette["bg"], fg=palette["text_dim"],
                     font=theme.font(7), anchor="w").pack(fill="x", pady=(0, 8))
        self.card = tk.Frame(self, bg=palette["card"], highlightthickness=1,
                             highlightbackground=palette["border"])
        self.card.pack(fill="x")
        self._first = True

    def add(self, row: SettingRow) -> None:
        if not self._first:
            tk.Frame(self.card, bg=self.p["border"], height=1).pack(fill="x", padx=14)
        self._first = False
        row.pack(fill="x", padx=14)


class SettingsPage(tk.Frame):
    def __init__(self, master, app):
        super().__init__(master, bg=app.p["bg"])
        self.app = app
        self.p = app.p
        self._build()

    def _build(self) -> None:
        p = self.p
        cfg = self.app.cfg
        header = tk.Frame(self, bg=p["bg"])
        header.pack(fill="x", padx=26, pady=(22, 8))
        tk.Label(header, text="设置", bg=p["bg"], fg=p["text"], font=theme.font(15, True)).pack(anchor="w")
        tk.Label(header, text="外观、安装位置、网络加速与更新策略", bg=p["bg"], fg=p["text_muted"],
                 font=theme.font(8)).pack(anchor="w", pady=(4, 0))

        foot = tk.Frame(self, bg=p["bg"])
        foot.pack(side="bottom", fill="x", padx=26, pady=(0, 12))
        self.status_lbl = tk.Label(foot, text="", bg=p["bg"], fg=p["text_dim"],
                                   font=theme.font(8), anchor="w")
        self.status_lbl.pack(side="left")
        wrap = ScrollFrame(self, p, bg=p["bg"])
        wrap.pack(fill="both", expand=True, padx=26, pady=(4, 10))
        body = wrap.inner
        body.grid_columnconfigure(0, weight=1)

        # 外观
        g1 = Group(body, p, "外观")
        g1.grid(row=0, column=0, sticky="ew", pady=(6, 18))
        themes = tk.Frame(g1.card, bg=p["card"])
        themes.pack(fill="x", padx=14, pady=12)
        self.theme_btns = {}
        for key, label, desc in (("dark", "深色", "科技感，适合录屏"), ("light", "浅色", "干净，久看不累")):
            box = tk.Frame(themes, bg=p["input"], highlightthickness=2,
                           highlightbackground=p["accent"] if cfg.get("theme") == key else p["border"],
                           cursor="hand2")
            box.pack(side="left", fill="x", expand=True, padx=(0, 10))
            inner = tk.Frame(box, bg=p["input"])
            inner.pack(fill="x", padx=12, pady=10)
            tk.Label(inner, text=label, bg=p["input"], fg=p["text"], font=theme.font(9, True)).pack(anchor="w")
            tk.Label(inner, text=desc, bg=p["input"], fg=p["text_dim"], font=theme.font(7)).pack(anchor="w")
            for w in (box, inner):
                w.bind("<Button-1>", lambda _e, k=key: self._set_theme(k))
            self.theme_btns[key] = box

        # 安装与存储
        g2 = Group(body, p, "安装与存储")
        g2.grid(row=1, column=0, sticky="ew", pady=(0, 18))
        path_row = tk.Frame(g2.card, bg=p["card"])
        path_row.pack(fill="x", padx=14, pady=10)
        self.path_entry = Entry(path_row, p, width=40, parent_bg=p["card"])
        self.path_entry.set(cfg["install_root"])
        self.path_entry.pack(side="left", fill="x", expand=True)
        self.path_entry.entry.bind("<Return>", lambda _e: self._save_root())
        self.path_entry.entry.bind("<KP_Enter>", lambda _e: self._save_root())
        self.path_entry.entry.bind("<FocusOut>", lambda _e: self._save_root())
        RoundedButton(path_row, "浏览", self._pick_root, width=54, kind="ghost",
                      palette=p, parent_bg=p["card"]).pack(side="left", padx=(8, 0))

        keep_row = tk.Frame(g2.card, bg=p["card"])
        keep_row.pack(fill="x", padx=14, pady=(0, 12))
        tk.Label(keep_row, text="历史版本保留数量", bg=p["card"], fg=p["text"],
                 font=theme.font(9)).pack(side="left")
        tk.Label(keep_row, text="回滚用的备份数量，越多占用越大", bg=p["card"], fg=p["text_dim"],
                 font=theme.font(7)).pack(side="left", padx=(10, 0))
        self.keep_var = tk.StringVar(value=str(cfg.get("keep_backups", 3)))
        spin = tk.Spinbox(keep_row, from_=0, to=20, width=4, textvariable=self.keep_var,
                          bg=p["input"], fg=p["text"], buttonbackground=p["card"], relief="flat",
                          font=theme.font(9), highlightthickness=1, highlightbackground=p["border"],
                          command=self._save_numeric)
        spin.pack(side="right")
        spin.bind("<FocusOut>", lambda _e: self._save_numeric())
        spin.bind("<Return>", lambda _e: self._save_numeric())
        spin.bind("<KP_Enter>", lambda _e: self._save_numeric())

        # 网络加速
        g3 = Group(body, p, "网络加速", "下载走镜像中转，只影响本工具，不改系统网络设置")
        g3.grid(row=2, column=0, sticky="ew", pady=(0, 18))
        mirror_opts = [(label, val) for label, val in cfgmod.MIRRORS]
        g3.add(SettingRow(
            g3.card, p, "下载镜像", "GitHub 下载慢时切换，失败会自动回落直连",
            lambda parent: Dropdown(parent, p, mirror_opts, cfg.get("mirror", ""),
                                    self._save_mirror, parent_bg=p["card"])))

        def proxy_ctl(parent):
            e = Entry(parent, p, placeholder="http://127.0.0.1:7890（可选）", width=24,
                      parent_bg=p["card"])
            e.set(cfg.get("proxy", ""))
            for seq in ("<FocusOut>", "<Return>", "<KP_Enter>"):
                e.entry.bind(seq, lambda _e: self._save_text("proxy", e.get()))
            return e

        g3.add(SettingRow(g3.card, p, "代理地址", "只给本工具使用，不修改系统代理", proxy_ctl))

        def token_ctl(parent):
            box = tk.Frame(parent, bg=p["card"])
            e = Entry(box, p, placeholder="ghp_xxx（可选）", width=22, parent_bg=p["card"], show="•")
            e.pack(side="left")
            e.set(cfg.get("token", ""))

            def save_token(*_a):
                val = e.get()
                self._save_text("token", val)
                if val:
                    self._flash(f"Token 已保存（{len(val)} 位），之后的检查都会带上它", "ok")
                else:
                    self._flash("Token 已清空，回到匿名 60 次/小时", "warn")

            btn = RoundedButton(box, "保存", save_token, width=52, kind="primary",
                                palette=p, parent_bg=p["card"], font_size=9)
            btn.pack(side="left", padx=(8, 0))
            # 回车、点保存、失去焦点 三条路都能存下，免得填了没生效
            e.entry.bind("<Return>", save_token)
            e.entry.bind("<KP_Enter>", save_token)
            e.entry.bind("<FocusOut>", lambda _e: self._save_text("token", e.get()))

            hint = tk.Label(box, text="如何获取 Token？", bg=p["card"], fg=p["blue"],
                            font=theme.font(8), cursor="hand2")
            hint.pack(side="left", padx=(10, 0))
            hint.bind("<Button-1>", lambda _e: self._token_help())
            hint.bind("<Enter>", lambda _e: hint.configure(font=theme.font(8, True)))
            hint.bind("<Leave>", lambda _e: hint.configure(font=theme.font(8)))
            return box

        g3.add(SettingRow(g3.card, p, "GitHub Token",
                          "匿名额度 60 次/小时，填了之后 5000 次/小时；仅保存在本机", token_ctl))

        # 行为
        g4 = Group(body, p, "行为")
        g4.grid(row=3, column=0, sticky="ew", pady=(0, 30))
        g4.add(SettingRow(g4.card, p, "启动时自动检查更新",
                          "打开工具后自动查一遍列表里的软件",
                          lambda parent: Toggle(parent, p, cfg.get("auto_check_on_start", True),
                                                lambda v: self._save_bool("auto_check_on_start", v),
                                                parent_bg=p["card"])))
        g4.add(SettingRow(g4.card, p, "包含预发布版本（Pre-release）",
                          "尝鲜用，可能不稳定",
                          lambda parent: Toggle(parent, p, cfg.get("include_prerelease", False),
                                                lambda v: self._save_bool("include_prerelease", v),
                                                parent_bg=p["card"])))
        g4.add(SettingRow(g4.card, p, "安装前自动备份旧版本",
                          "关闭后升级会直接覆盖，无法回滚",
                          lambda parent: Toggle(parent, p, cfg.get("auto_backup", True),
                                                lambda v: self._save_bool("auto_backup", v),
                                                parent_bg=p["card"])))

        def interval_ctl(parent):
            box = tk.Frame(parent, bg=p["card"])
            cur_h = float(cfg.get("watch_interval_hours", 3) or 3)
            preset = str(int(cur_h)) if cur_h in (1, 3, 5, 10) else "custom"

            def apply(value: str) -> None:
                try:
                    h = float(value)
                except (TypeError, ValueError):
                    return
                if h <= 0:
                    return
                h = min(h, 168.0)
                self.app.cfg["watch_interval_hours"] = h
                cfgmod.save_config(self.app.cfg)
                self.app._start_watch_timer()

            def on_pick(value: str) -> None:
                if value == "custom":
                    custom.pack(side="left", padx=(8, 0))
                    custom.entry.focus_set()
                    return
                custom.pack_forget()
                apply(value)

            custom = Entry(box, p, placeholder="小时数，如 2", width=10, parent_bg=p["card"])
            custom.set(str(cur_h) if preset == "custom" else "")
            custom.entry.bind("<FocusOut>", lambda _e: apply(custom.get()))
            custom.entry.bind("<Return>", lambda _e: apply(custom.get()))

            Dropdown(box, p, [("1", "每 1 小时"), ("3", "每 3 小时"), ("5", "每 5 小时"),
                              ("10", "每 10 小时"), ("custom", "自定义（小时）…")],
                     preset, on_pick, width=104, parent_bg=p["card"]).pack(side="left")
            if preset == "custom":
                custom.pack(side="left", padx=(8, 0))
            return box

        g4.add(SettingRow(g4.card, p, "特别关注自动检测",
                          "间隔单位：小时。只查被特别关注的软件；填 GitHub Token 后更稳",
                          interval_ctl))

        def close_ctl(parent):
            box = tk.Frame(parent, bg=p["card"])

            def reset():
                self.app.cfg["close_action"] = "ask"
                cfgmod.save_config(self.app.cfg)
                for w in box.winfo_children():
                    w.destroy()
                build()

            def build():
                Dropdown(box, p,
                         [("ask", "每次询问"), ("minimize", "最小化到任务栏"),
                          ("exit", "直接退出")],
                         self.app.cfg.get("close_action", "ask"),
                         lambda v: self._save_text("close_action", v),
                         width=140, parent_bg=p["card"]).pack(side="left")
                RoundedButton(box, "恢复提示", reset, width=78, kind="ghost", palette=p,
                              parent_bg=p["card"], font_size=8).pack(side="left", padx=(8, 0))

            build()
            return box

        g4.add(SettingRow(g4.card, p, "关闭窗口时",
                          "选「每次询问」时关闭会弹确认框；「恢复提示」可一键改回",
                          close_ctl))

        def preview_ctl(parent):
            def preview():
                watched = set(self.app.cfg.get("watched", []))
                names = [a.get("name") or a.get("repo") for a in self.app.cfg.get("apps", [])
                         if a.get("repo") in watched]
                self.app.show_update_notify((names or ["Gopeed", "TrafficMonitor"])[:2])
                self.app.toast("这就是最小化时的提醒样式（6 秒后自动消失）", "ok")

            box = tk.Frame(parent, bg=p["card"])
            RoundedButton(box, "预览提醒样式", preview, width=104, kind="ghost", palette=p,
                          parent_bg=p["card"], font_size=8).pack(side="left")
            return box

        g4.add(SettingRow(g4.card, p, "有更新时的提醒",
                          "主窗口最小化时，特别关注的软件有更新会在右下角弹窗提醒，6 秒后自动消失",
                          preview_ctl))

        self.saved_lbl = tk.Label(foot, text=f"配置文件：{cfgmod.CONFIG_PATH}", bg=p["bg"],
                                  fg=p["text_dim"], font=theme.font(7), anchor="w")
        self.saved_lbl.pack(side="left")
        RoundedButton(foot, "打开配置目录", lambda: __import__("subprocess").Popen(
            ["explorer", str(cfgmod.data_dir())]), width=104, kind="ghost", palette=p,
            parent_bg=p["bg"]).pack(side="right")

        self._install_click_commit()

    # ---------- 输入框统一提交 ----------
    def _install_click_commit(self) -> None:
        """点设置页里任意空白处，就把正在编辑的输入框提交掉。

        Tk 的 <FocusOut> 只在焦点真正转移时才触发，点纯 Label/Frame 不会触发，
        所以以前填了 Token 或代理之后随手点一下别处，值就丢了。
        """
        try:
            self.winfo_toplevel().bind_all("<Button-1>", self._commit_on_click, add="+")
            self.winfo_toplevel().bind_all("<FocusIn>", self._note_focus, add="+")
        except tk.TclError:
            pass

    def _note_focus(self, event) -> None:
        """记住最后聚焦的输入框，点空白时用它来提交。"""
        w = event.widget
        me = str(self)
        if isinstance(w, (tk.Entry, tk.Spinbox)) and (
                str(w) == me or str(w).startswith(me + ".")):
            self._active_entry = w

    def _commit_on_click(self, event) -> None:
        try:
            if not self.winfo_exists():
                return
            w = event.widget
        except tk.TclError:
            return
        me = str(self)
        if str(w) != me and not str(w).startswith(me + "."):
            return
        if isinstance(w, (tk.Entry, tk.Spinbox)):
            return
        target = None
        try:
            cur = self.focus_get()
        except tk.TclError:
            cur = None
        for cand in (cur, getattr(self, "_active_entry", None)):
            if isinstance(cand, (tk.Entry, tk.Spinbox)):
                try:
                    if cand.winfo_exists():
                        target = cand
                        break
                except tk.TclError:
                    continue
        if target is None:
            return
        self._active_entry = None
        try:
            target.event_generate("<FocusOut>")
        except tk.TclError:
            pass

    # ---------- 保存 ----------
    def _set_theme(self, key: str) -> None:
        if key == self.app.cfg.get("theme"):
            return
        self.app.apply_theme(key)

    def _pick_root(self) -> None:
        d = filedialog.askdirectory(parent=self, initialdir=self.app.cfg["install_root"])
        if d:
            self.path_entry.set(d)
            self._save_text("install_root", d)
            self._flash(f"安装位置已改为 {d}", "ok")

    def _save_root(self) -> None:
        """手输的安装目录也要能存下来（原来只有「浏览」才会写入）。"""
        old = self.app.cfg.get("install_root", "")
        val = self.path_entry.get().strip().strip('"')
        if not val:
            self.path_entry.set(old)
            return
        if val == old:
            return
        self.app.cfg["install_root"] = val
        cfgmod.save_config(self.app.cfg)
        if Path(val).exists():
            self._flash(f"安装位置已保存：{val}", "ok")
        else:
            self._flash(f"安装位置已保存：{val}（该文件夹还不存在，安装时会自动创建）", "warn")

    def _save_text(self, key: str, value: str) -> None:
        self.app.cfg[key] = value
        cfgmod.save_config(self.app.cfg)

    def _flash(self, msg: str, level: str = "ok") -> None:
        """底部一行临时提示，几秒后自动清掉。"""
        if not hasattr(self, "status_lbl"):
            return
        color = {"ok": self.p["accent"], "error": self.p["red"],
                 "warn": self.p["orange"]}.get(level, self.p["text_muted"])
        self.status_lbl.configure(text=msg, fg=color)
        self._flash_seq = getattr(self, "_flash_seq", 0) + 1
        seq = self._flash_seq

        def reset():
            if seq == self._flash_seq:
                self.status_lbl.configure(text="")

        self.after(6000, reset)

    def _token_help(self) -> None:
        from .dialogs import TokenHelpDialog
        TokenHelpDialog(self)

    def _save_bool(self, key: str, value: bool) -> None:
        self.app.cfg[key] = value
        cfgmod.save_config(self.app.cfg)

    def _save_mirror(self, value: str) -> None:
        self.app.cfg["mirror"] = value
        cfgmod.save_config(self.app.cfg)

    def _save_numeric(self) -> None:
        try:
            v = max(0, min(20, int(self.keep_var.get())))
        except (TypeError, ValueError):
            v = 3
        self.keep_var.set(str(v))
        self.app.cfg["keep_backups"] = v
        cfgmod.save_config(self.app.cfg)