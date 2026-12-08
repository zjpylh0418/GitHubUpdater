"""软件库页：列表、检查更新、安装、回滚、卸载入口。"""
from __future__ import annotations

import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from typing import Any

from .. import config as cfgmod
from .. import installer, uninstaller
from ..github import (asset_kind, fetch_latest, fetch_releases, is_newer,
                      newest_prerelease, parse_version, pick_asset, tag_of)
from ..net import Cancelled, SpeedMeter, human_size, human_speed
from . import theme
from .dialogs import (AddAppDialog, MessageModal, RepoDialog, RollbackDialog,
                      UninstallDialog)
from .widgets import Entry, IconBadge, Pill, RoundedButton, ScrollFrame, draw_round_rect

FILTERS = [("all", "全部"), ("update", "有更新"), ("installed", "已安装"), ("missing", "未安装")]

STATUS_META = {
    "unknown": ("未检查", "text_muted", "card_hover"),
    "checking": ("检查中", "blue", "blue_soft"),
    "update": ("有更新", "accent", "accent_soft"),
    "latest": ("已是最新", "text_muted", "card_hover"),
    "not_installed": ("未安装", "orange", "orange_soft"),
    "error": ("检查失败", "red", "red_soft"),
}


def _slim(r: dict[str, Any]) -> dict[str, Any]:
    """版本列表只留弹框和下载要用的字段，别把 release 正文也塞进内存。"""
    return {
        "tag_name": r.get("tag_name") or "",
        "name": r.get("name") or "",
        "prerelease": bool(r.get("prerelease")),
        "published_at": r.get("published_at") or "",
        "html_url": r.get("html_url") or "",
        "assets": [
            {"name": a.get("name", ""), "size": a.get("size") or 0,
             "browser_download_url": a.get("browser_download_url", "")}
            for a in (r.get("assets") or [])
        ],
    }


class AppRow(tk.Frame):
    """一行软件卡片。"""

    def __init__(self, master, page: "LibraryPage", app: dict[str, Any]):
        self.p = page.p
        super().__init__(master, bg=self.p["card"], highlightthickness=1,
                         highlightbackground=self.p["border"], highlightcolor=self.p["border"], bd=0)
        self.page = page
        self.app = app
        self.state: dict[str, Any] = {"status": "unknown", "current": "", "latest": ""}
        self._build()

    @property
    def key(self) -> str:
        """列表与事件用的唯一键：有仓库用 owner/repo，没有就用名字占位。"""
        return self.app.get("repo") or f"local::{self.app.get('name', '')}"

    def _build(self) -> None:
        p = self.p
        pad = {"padx": (14, 6), "pady": 12}
        # 中间信息列吃掉多余宽度，右侧按钮组统一贴右；名称区给个最小宽度免得挤
        self.grid_columnconfigure(1, weight=1, minsize=100)

        icon_wrap = tk.Frame(self, bg=p["card"])
        icon_wrap.grid(row=0, column=0, padx=(14, 0), pady=12)
        self.icon = IconBadge(icon_wrap, self.app.get("name") or self.key,
                              size=40, parent_bg=p["card"], light=p["name"] == "light")
        self.icon.pack()

        info = tk.Frame(self, bg=p["card"])
        info.grid(row=0, column=1, sticky="w", padx=(12, 6), pady=12)
        self.name_lbl = tk.Label(info, text=self._name_text(), bg=p["card"],
                                 fg=p["text"], font=theme.font(10, True), anchor="w",
                                 justify="left", wraplength=200)
        self.name_lbl.pack(anchor="w")
        self.repo_lbl = tk.Label(info, text=self._repo_text(), bg=p["card"], fg=p["text_dim"],
                                 font=theme.font(8), anchor="w", cursor="hand2",
                                 justify="left", wraplength=210)
        self.repo_lbl.pack(anchor="w", pady=(2, 0))
        self.repo_lbl.bind("<Button-1>", lambda _e: self._open_repo_page())

        ver = tk.Frame(self, bg=p["card"], width=168, height=46)
        ver.grid(row=0, column=2, sticky="w", padx=(4, 8))
        # 宽度锁死，各行版本块才能对齐（否则提示文字长短不一会把整列推来推去）
        ver.grid_propagate(False)
        self.ver_lbl = tk.Label(ver, text="—", bg=p["card"], fg=p["text_muted"], font=theme.font(9),
                                anchor="w", justify="left", wraplength=164)
        self.ver_lbl.pack(anchor="w", fill="x")
        self.ver_hint = tk.Label(ver, text="", bg=p["card"], fg=p["text_dim"], font=theme.font(7),
                                 anchor="w", justify="left", wraplength=164)
        self.ver_hint.pack(anchor="w", fill="x", pady=(2, 0))

        self.pill_holder = tk.Frame(self, bg=p["card"], width=76)
        self.pill_holder.grid(row=0, column=3, padx=(0, 10))
        self.pill_holder.grid_propagate(False)

        btns = tk.Frame(self, bg=p["card"])
        btns.grid(row=0, column=4, padx=(0, 14), sticky="e")
        self.main_btn = RoundedButton(btns, "检查", self._on_main, width=96,
                                      palette=p, kind="primary", parent_bg=p["card"])
        self.main_btn.pack(side="left", padx=3)
        self.rollback_btn = RoundedButton(btns, "回滚", self._on_rollback, width=48,
                                          palette=p, kind="ghost", parent_bg=p["card"])
        self.rollback_btn.pack(side="left", padx=3)
        self.uninstall_btn = RoundedButton(btns, "卸载", self._on_uninstall, width=48,
                                           palette=p, kind="danger", parent_bg=p["card"])
        self.uninstall_btn.pack(side="left", padx=3)
        self.open_btn = RoundedButton(btns, "目录", self._on_open, width=50,
                                      palette=p, kind="ghost", parent_bg=p["card"])
        self.open_btn.pack(side="left", padx=3)
        self.remove_btn = RoundedButton(btns, "移出", self._on_remove, width=50,
                                        palette=p, kind="ghost", parent_bg=p["card"])
        self.remove_btn.pack(side="left", padx=3)

    # ---------- 状态渲染 ----------
    def _repo_text(self) -> str:
        return self.app.get("repo") or "未填写仓库地址"

    def _name_text(self) -> str:
        """就地管理的软件在名字后面标一下在哪个盘，免得以为还在 C 盘。"""
        name = self.app.get("name") or self.key
        local = (self.app.get("local_dir") or "").strip()
        if not local:
            base = cfgmod.app_dir_for(self.page.app.cfg, self.app)
            local = str(cfgmod.load_meta(base).get("local_dir") or "").strip()
        if local:
            drive = (Path(local).drive or "").rstrip(":")
            if drive:
                return f"{name}（{drive}盘）"
        return name

    def refresh(self) -> None:
        p = self.p
        st = self.state
        status = st.get("status", "unknown")
        cur = st.get("current") or ""
        latest = st.get("latest") or ""
        label, fg_key, bg_key = STATUS_META.get(status, STATUS_META["unknown"])

        for w in self.pill_holder.winfo_children():
            w.destroy()

        # 没填仓库地址的条目：不能检查更新，按钮换成「添加仓库地址」
        if not self.app.get("repo"):
            Pill(self.pill_holder, "待填", p["orange"], p["orange_soft"], p["card"]).pack(
                anchor="w", pady=(2, 0))
            self.ver_lbl.configure(text="—", fg=p["text_muted"])
            size_txt = self._size_text(self.state)
            self.ver_hint.configure(text="待填仓库" + size_txt, fg=p["text_dim"])
            # 没备份也让它能点：点下去会解释原因，并提议先备份当前版本
            self.rollback_btn.set_enabled(True)
            # 扫描进来的软件也允许卸载：卸载时会按注册表里的卸载信息处理
            self.uninstall_btn.set_enabled(True)
            self.main_btn.set_text("添加仓库地址")
            self.main_btn.set_enabled(True)
            return

        size_txt = self._size_text(st)
        self.repo_lbl.configure(text=self._repo_text())
        self.name_lbl.configure(text=self._name_text())
        Pill(self.pill_holder, label, p[fg_key], p[bg_key], p["card"]).pack(anchor="w", pady=(2, 0))

        if cur and latest and status in ("update", "latest"):
            if cur == latest:
                self.ver_lbl.configure(text=cur, fg=p["text"])
                self.ver_hint.configure(text="最新版本" + size_txt, fg=p["text_dim"])
            else:
                self.ver_lbl.configure(text=f"{cur}  →  {latest}", fg=p["text"])
                delta = "可升级" if status == "update" else "最新版本"
                self.ver_hint.configure(text=delta + size_txt,
                                        fg=p["accent"] if status == "update" else p["text_dim"])
        elif latest and not cur and st.get("installed"):
            # 本地确实有一份（比如扫进来的绿色包），只是认不出版本号
            self.ver_lbl.configure(text=f"已装 · 最新 {latest}", fg=p["text"])
            self.ver_hint.configure(text=size_txt.lstrip(" ·"), fg=p["text_dim"])
        elif latest and not cur:
            self.ver_lbl.configure(text=f"最新 {latest}", fg=p["text_muted"])
            self.ver_hint.configure(text="尚未安装" + size_txt, fg=p["text_dim"])
        elif cur:
            self.ver_lbl.configure(text=f"当前 {cur}", fg=p["text"])
            self.ver_hint.configure(text=size_txt.lstrip(" ·"), fg=p["text_dim"])
        else:
            # 检查失败时不要把"—"说成"未检查"，两者含义不同
            self.ver_lbl.configure(text="—" if status == "error" else "未检查",
                                   fg=p["text_dim"])
            self.ver_hint.configure(text=size_txt.lstrip(" ·"), fg=p["text_dim"])

        self.rollback_btn.set_enabled(True)
        self.uninstall_btn.set_enabled(bool(cur) or self.page.has_local_files(self.app))

        note = (self.state.get("note") or "").strip()
        if note:
            # 直接换掉提示行，别把行撑宽（体积信息在「目录」里也能看到）
            self.ver_hint.configure(text=note,
                                    fg=p["orange"] if "预发布" in note else p["text_dim"])

        if status == "checking":
            self.main_btn.set_text("…"); self.main_btn.set_enabled(False)
        elif status == "update":
            self.main_btn.set_text("更新"); self.main_btn.set_enabled(True)
        elif status == "not_installed":
            self.main_btn.set_text("下载安装"); self.main_btn.set_enabled(True)
        elif status == "latest":
            if st.get("installed") and not st.get("current"):
                # 认不出版本时给个手动入口，想换版本就点这里挑
                self.main_btn.set_text("选版本")
            else:
                self.main_btn.set_text("检查更新")
            self.main_btn.set_enabled(True)
        elif status == "error":
            self.main_btn.set_text("重试"); self.main_btn.set_enabled(True)
        else:
            self.main_btn.set_text("检查"); self.main_btn.set_enabled(True)

    def _backups(self):
        # 每次 refresh 都要问一次，扫盘太贵，缓存 5 秒
        now = time.time()
        hit = self.page.bak_cache.get(self.key)
        if hit and now - hit[0] < 5:
            return hit[1]
        res = installer.list_backups(self.page.app.cfg, self.app)
        self.page.bak_cache[self.key] = (now, res)
        return res

    def _size_text(self, st: dict) -> str:
        """版本后面附上体积：已装看本地占用，没装看安装包大小。"""
        n = self.page.sizes.get(self.key) or 0
        if st.get("current") or n:
            if n:
                return f" · 占用 {human_size(n)}"
            return ""
        asset = st.get("asset") or {}
        n = asset.get("size") or 0
        if n:
            return f" · 安装包 {human_size(n)}"
        return ""

    # ---------- 交互 ----------
    def _open_repo_page(self) -> None:
        repo = self.app.get("repo")
        if repo:
            webbrowser.open(f"https://github.com/{repo}")
        else:
            self.page.toast("还没有仓库地址，先点「添加仓库地址」", "warn")

    def _on_main(self) -> None:
        if not self.app.get("repo"):
            RepoDialog(self.page, self.app, self)
            return
        self.page.do_install_or_update(self)

    def _on_rollback(self) -> None:
        backups = self._backups()
        if backups:
            RollbackDialog(self.page, self.app, self, backups)
            return
        # 没有历史备份：把原因说清楚，并直接提议备份现在这版，方便以后回滚
        name = self.app.get("name") or self.app.get("repo") or "这个软件"
        text = (f"「{name}」还没有可回滚的历史版本。\n\n"
                "备份是在「覆盖安装」时自动生成的：更新前会把当时那份完整存下来。"
                "如果它从没在这个工具里升级过，就不会有备份。\n\n"
                "现在可以把当前版本完整备份一份（原文件不动），以后再升级就能回滚到这里。")
        box: dict[str, Any] = {}

        def backup_now() -> None:
            try:
                box["d"].destroy()
            except (KeyError, tk.TclError):
                pass
            self.page.toast(f"正在备份 {name} 当前版本…")

            def work():
                return installer.backup_current(self.page.app.cfg, self.app)

            def done(res) -> None:
                if isinstance(res, Exception) or not res.ok:
                    msg = res if isinstance(res, Exception) else res.message
                    self.page.toast(f"备份失败：{msg}", "error")
                    return
                self.page.bak_cache.pop(self.key, None)
                self.page.toast(res.message, "ok")
                self.page.reload()
                self._on_rollback()

            self.page.app.run_bg(work, done)

        box["d"] = MessageModal(
            self.page, "还没有历史备份", text, width=500,
            buttons=[("取消", lambda: box["d"].destroy(), "ghost"),
                     ("备份当前版本", backup_now, "primary")])

    def _on_uninstall(self) -> None:
        # 第二个参数是单个软件的配置字典，不是 App 实例
        try:
            UninstallDialog(self.page, self.app, self)
        except Exception as e:  # noqa: BLE001
            # 构造中途出错时，残留的模态窗口会占住鼠标，这里一并清掉
            for win in self.page.app.winfo_children():
                if isinstance(win, tk.Toplevel):
                    try:
                        win.grab_release()
                        win.destroy()
                    except tk.TclError:
                        pass
            self.page.toast(f"打开卸载窗口失败：{e}", "error")

    def _on_open(self) -> None:
        p = installer.app_paths(self.page.app.cfg, self.app)
        target = p["current"] if p["current"].exists() else p["base"]
        installer.open_folder(target)

    def _on_remove(self) -> None:
        """只从管理列表里移出，不动已安装的文件。"""
        self.page.remove_app(self.app)


class LibraryPage(tk.Frame):
    def __init__(self, master, app):
        super().__init__(master, bg=app.p["bg"])
        self.app = app
        self.p = app.p
        self.rows: dict[str, AppRow] = {}
        self.filter = "all"
        self.search = ""
        self._cancel = threading.Event()
        self._busy = False
        self._speed = SpeedMeter()
        self._autochecked = False
        self.sizes: dict[str, int] = {}
        self.bak_cache: dict[str, tuple[float, list]] = {}
        self._build()
        self.reload()

    # ---------- 布局 ----------
    def _build(self) -> None:
        p = self.p
        # 只留一列拉伸，否则空着的第 1 列会抢走一半宽度，全屏时列表缩在中间
        self.grid_rowconfigure(2, weight=1)
        self.grid_columnconfigure(0, weight=1)

        header = tk.Frame(self, bg=p["bg"])
        header.grid(row=0, column=0, sticky="ew", padx=26, pady=(22, 0))
        header.grid_columnconfigure(0, weight=1)
        left = tk.Frame(header, bg=p["bg"])
        left.grid(row=0, column=0, sticky="w")
        tk.Label(left, text="软件库", bg=p["bg"], fg=p["text"],
                 font=theme.font(15, True)).pack(anchor="w")
        tk.Label(left, text="检查 GitHub Release、自动下载安装，随时回滚到上一个版本",
                 bg=p["bg"], fg=p["text_muted"], font=theme.font(8)).pack(anchor="w", pady=(4, 0))

        right = tk.Frame(header, bg=p["bg"])
        right.grid(row=0, column=1, sticky="e")
        RoundedButton(right, "检查全部更新", self.check_all, width=102, kind="ghost",
                      palette=p, parent_bg=p["bg"], font_size=9).pack(side="left", padx=(0, 8))
        self.watch_btn = RoundedButton(right, "☆ 特别关注", self.open_watched, width=94, kind="ghost",
                                       palette=p, parent_bg=p["bg"], font_size=9)
        self.watch_btn.pack(side="left", padx=(0, 8))
        RoundedButton(right, "扫描本地", self.scan_local, width=88, kind="ghost",
                      palette=p, parent_bg=p["bg"], font_size=9).pack(side="left", padx=(0, 8))
        RoundedButton(right, "＋ 添加软件", self.add_app, width=96, kind="primary",
                      palette=p, parent_bg=p["bg"], font_size=9, bold=True).pack(side="left")

        bar = tk.Frame(self, bg=p["bg"])
        bar.grid(row=1, column=0, sticky="ew", padx=26, pady=(16, 10))
        bar.grid_columnconfigure(2, weight=1)

        self.search_entry = Entry(bar, p, placeholder="搜索软件或仓库…", width=26, parent_bg=p["bg"])
        self.search_entry.grid(row=0, column=0, sticky="w")
        self.search_entry.entry.bind("<KeyRelease>", self._on_search)

        chips = tk.Frame(bar, bg=p["bg"])
        chips.grid(row=0, column=1, padx=(14, 0))
        self.chip_widgets = {}
        for key, label in FILTERS:
            chip = tk.Label(chips, text=label, bg=p["bg"], fg=p["text_muted"],
                            font=theme.font(8), padx=10, pady=4, cursor="hand2")
            chip.pack(side="left", padx=2)
            chip.bind("<Button-1>", lambda _e, k=key: self.set_filter(k))
            self.chip_widgets[key] = chip

        self.count_lbl = tk.Label(bar, text="", bg=p["bg"], fg=p["text_dim"], font=theme.font(8))
        self.count_lbl.grid(row=0, column=3, sticky="e")

        list_wrap = tk.Frame(self, bg=p["bg"])
        list_wrap.grid(row=2, column=0, sticky="nsew", padx=18)
        list_wrap.grid_rowconfigure(0, weight=1)
        list_wrap.grid_columnconfigure(0, weight=1)
        self._list_wrap = list_wrap
        self.scroll = ScrollFrame(list_wrap, p, bg=p["bg"])
        self.scroll.grid(row=0, column=0, sticky="nsew")
        self.inner = self.scroll.inner
        self.inner.grid_columnconfigure(0, weight=1)

        foot = tk.Frame(self, bg=p["bg"], height=46)
        foot.grid(row=3, column=0, sticky="ew", padx=26, pady=(4, 6))
        foot.grid_columnconfigure(1, weight=1)
        self.bar_cv = tk.Canvas(foot, height=22, bg=p["bg"], highlightthickness=0, bd=0)
        self.bar_cv.grid(row=0, column=0, columnspan=3, sticky="ew")
        self.bar_cv.bind("<Configure>", lambda _e: self._draw_progress())
        self.progress_visible = False
        self.progress_ratio = 0.0

        self.status_lbl = tk.Label(foot, text="就绪", bg=p["bg"], fg=p["text_dim"],
                                   font=theme.font(8), anchor="w")
        self.status_lbl.grid(row=1, column=0, sticky="w")
        self.speed_lbl = tk.Label(foot, text="", bg=p["bg"], fg=p["text_dim"],
                                  font=theme.font(8), anchor="e")
        self.speed_lbl.grid(row=1, column=2, sticky="e")
        self.cancel_btn = RoundedButton(foot, "取消", self._cancel_download, width=48, height=22,
                                        kind="ghost", palette=p, parent_bg=p["bg"], font_size=8)
        self.cancel_btn.grid(row=1, column=3, padx=(8, 0))
        self.cancel_btn.grid_remove()

        self.set_filter("all")

        # 宽屏（全屏）时把内容限制在 1280 以内居中，免得一行拉得太长显得空
        self._flow_parts = [header, bar, list_wrap, foot]
        self.bind("<Configure>", self._fit_width)

    def _fit_width(self, e=None) -> None:
        w = (e.width if e is not None else self.winfo_width())
        if w <= 1:
            return
        # 内容最宽 1660：1080p 全屏基本铺满，超宽屏也不会拉成一条长线
        margin = max(26, (w - 1660) // 2)
        if getattr(self, "_margin", None) == margin:
            return
        self._margin = margin
        for wdg in getattr(self, "_flow_parts", []):
            try:
                wdg.grid_configure(padx=(margin if wdg is not self._list_wrap else margin - 8,
                                         margin if wdg is not self._list_wrap else margin - 8))
            except tk.TclError:
                pass

    def _draw_progress(self) -> None:
        p = self.p
        cv = self.bar_cv
        cv.delete("all")
        w = cv.winfo_width()
        if not self.progress_visible or w <= 4:
            return
        y = 11
        cv.create_line(0, y, w, y, fill=p["border"], width=3)
        x = max(4, w * min(1.0, max(0.0, self.progress_ratio)))
        cv.create_line(0, y, x, y, fill=p["accent"], width=3)
        cv.create_oval(x - 3, y - 3, x + 3, y + 3, fill=p["accent"], outline=p["accent"])

    # ---------- 数据 ----------
    def reload(self) -> None:
        for w in self.inner.winfo_children():
            w.destroy()
        self.rows.clear()
        apps = self.app.cfg.get("apps", [])
        if not apps:
            self._empty_state()
        for i, a in enumerate(apps):
            row = AppRow(self.inner, self, a)
            # 用 pack 自上而下排，避免 grid 行配置残留把列表挤到下面
            row.pack(fill="x", padx=8, pady=8)
            row.refresh()
            self.rows[row.key] = row
        self._apply_filter()
        self.scroll.scroll_to_top()
        self._load_sizes()
        if apps and not self._autochecked and self.app.cfg.get("auto_check_on_start", True):
            self._autochecked = True
            self.after(600, self.check_all)

    def remove_app(self, app_cfg: dict) -> None:
        """把软件从管理列表里移出（不卸载、不删文件）。"""
        name = app_cfg.get("name") or app_cfg.get("repo") or "这个软件"
        has_files = self.has_local_files(app_cfg)
        text = (f"「{name}」将从管理列表里移除，之后不再检查它的更新。\n\n"
                "已安装的程序文件、备份和注册表都不会改动；"
                "想再管起来，用「＋ 添加软件」重新加一次即可。")
        if has_files:
            text += "\n\n如果要连程序一起删掉，请改用「卸载」。"
        box: dict[str, Any] = {}

        def do_remove() -> None:
            apps = self.app.cfg.get("apps", [])
            if app_cfg in apps:
                apps.remove(app_cfg)
            repo = (app_cfg.get("repo") or "").lower()
            if repo:
                self.app.cfg["watched"] = [
                    r for r in self.app.cfg.get("watched", [])
                    if (r or "").lower() != repo]
            cfgmod.save_config(self.app.cfg)
            self.sizes.pop(app_cfg.get("repo") or f"local::{app_cfg.get('name', '')}", None)
            self.reload()
            try:
                box["d"].destroy()
            except (KeyError, tk.TclError):
                pass
            self.toast(f"已从列表移除「{name}」，程序文件没动", "ok")

        box["d"] = MessageModal(
            self, "移出管理列表", text,
            buttons=[("取消", lambda: box["d"].destroy(), "ghost"),
                     ("移除管理", do_remove, "solid-danger")])

    def _load_sizes(self) -> None:
        """后台量一下各软件当前占用，量过的不重复算。"""
        def key_of(a: dict) -> str:
            return a.get("repo") or f"local::{a.get('name', '')}"

        todo = [a for a in self.app.cfg.get("apps", []) if key_of(a) not in self.sizes]
        if not todo:
            return
        cfg = self.app.cfg

        def work() -> dict:
            out: dict[str, int] = {}
            for a in todo:
                try:
                    p = installer.app_paths(cfg, a)
                    base = p["current"] if p["current"].exists() else p["base"]
                    if not base.exists():
                        det = (a.get("detected_dir") or "").strip()
                        if det and Path(det).exists():
                            base = Path(det)
                    if not base.exists() and not a.get("repo"):
                        # 以前加进来的老条目没存目录，去注册表里捞安装位置
                        try:
                            for e in uninstaller.scan_uninstall_entries(
                                    a.get("name", ""), base, a.get("display_name") or ""):
                                loc = (e.install_location or "").strip().strip('"')
                                if loc and Path(loc).exists():
                                    base = Path(loc)
                                    break
                        except Exception:  # noqa: BLE001
                            pass
                    if base.exists():
                        out[key_of(a)] = installer.dir_size(base)
                except Exception:  # noqa: BLE001
                    pass
            return out

        self.app.run_bg(work, self._sizes_done)

    def _sizes_done(self, res) -> None:
        if not isinstance(res, dict):
            return
        self.sizes.update(res)
        for row in self.rows.values():
            row.refresh()

    def _empty_state(self) -> None:
        p = self.p
        box = tk.Frame(self.inner, bg=p["bg"])
        box.pack(pady=(60, 0))
        tk.Label(box, text="还没有添加任何软件", bg=p["bg"], fg=p["text"],
                 font=theme.font(12, True)).pack()
        tk.Label(box, text="粘贴 GitHub 仓库地址（如 owner/repo），或扫描本机已装软件，就能跟踪它的 Release 更新",
                 bg=p["bg"], fg=p["text_muted"], font=theme.font(9)).pack(pady=(8, 16))
        btns = tk.Frame(box, bg=p["bg"])
        btns.pack()
        RoundedButton(btns, "添加软件", self.add_app, width=90, kind="primary",
                      palette=p, parent_bg=p["bg"]).pack(side="left", padx=4)
        RoundedButton(btns, "扫描本地", self.scan_local, width=100, kind="ghost",
                      palette=p, parent_bg=p["bg"]).pack(side="left", padx=4)

    def add_samples(self) -> None:
        samples = [
            {"repo": "GopeedLab/gopeed", "name": "Gopeed", "asset_pattern": "", "install_dir": ""},
            {"repo": "zhongyang219/TrafficMonitor", "name": "TrafficMonitor", "asset_pattern": "", "install_dir": ""},
            {"repo": "Klocman/Bulk-Crap-Uninstaller", "name": "BCUninstaller", "asset_pattern": "", "install_dir": ""},
        ]
        existing = {a.get("repo") for a in self.app.cfg["apps"]}
        for s in samples:
            if s["repo"] not in existing:
                self.app.cfg["apps"].append(s)
        cfgmod.save_config(self.app.cfg)
        self.reload()
        self.toast("已添加 3 个示例软件", "ok")

    def add_app(self) -> None:
        AddAppDialog(self, self.app)

    def scan_local(self) -> None:
        """扫描本机已安装软件，挑出能纳入管理的条目。"""
        from .dialogs import ScanDialog
        ScanDialog(self, self.app)

    def open_watched(self) -> None:
        from .dialogs import WatchedDialog
        WatchedDialog(self, self.app)

    def set_filter(self, key: str) -> None:
        self.filter = key
        for k, chip in self.chip_widgets.items():
            active = k == key
            chip.configure(bg=self.p["card_hover"] if active else self.p["bg"],
                           fg=self.p["text"] if active else self.p["text_muted"])
        self._apply_filter()

    def _on_search(self, _e) -> None:
        self.search = self.search_entry.get().lower()
        self._apply_filter()

    def _apply_filter(self) -> None:
        shown = 0
        total = len(self.rows)
        updates = 0
        visible = []
        for key, row in self.rows.items():
            st = row.state.get("status")
            if st == "update":
                updates += 1
            ok_filter = {
                "all": True,
                "update": st == "update",
                "installed": bool(row.state.get("current")),
                "missing": not row.state.get("current"),
            }.get(self.filter, True)
            text = f"{row.app.get('name','')} {row.app.get('repo','')}".lower()
            ok_search = not self.search or self.search in text
            if ok_filter and ok_search:
                visible.append(row)
                shown += 1
            else:
                row.pack_forget()
        # 重新 pack 一遍，保证过滤后顺序与原列表一致
        for row in visible:
            row.pack(fill="x", padx=8, pady=8)
        self.count_lbl.configure(text=f"{total} 个软件 · {updates} 个可更新" if total else "")
        self.app.set_update_badge(updates)
        if hasattr(self, "watch_btn"):
            n = len(self.app.cfg.get("watched", []))
            self.watch_btn.set_text(f"★ 特别关注 {n}" if n else "☆ 特别关注")
            self.watch_btn.set_width(108 if n else 94)

    def has_local_files(self, app: dict) -> bool:
        p = installer.app_paths(self.app.cfg, app)
        return p["current"].exists() or p["base"].exists()

    # ---------- 检查更新 ----------
    def check_all(self) -> None:
        rows = [r for r in self.rows.values() if r.app.get("repo")]
        if not rows:
            if self.rows:
                self.toast("这些条目还没填仓库地址，先点「添加仓库地址」", "warn")
            return
        skipped = len(self.rows) - len(rows)
        self.toast(f"正在检查 {len(rows)} 个软件的更新…")
        sem = threading.Semaphore(3)
        lock = threading.Lock()
        progress = {"left": len(rows), "fails": []}

        def finished(name: str, err: Exception | None) -> None:
            with lock:
                if err is not None:
                    progress["fails"].append((name, str(err)))
                progress["left"] -= 1
                left = progress["left"]
                fails = list(progress["fails"])
            if left > 0:
                return
            tail = f"（{skipped} 个未填仓库已跳过）" if skipped else ""
            if not fails:
                self.app.post("toast", msg=f"检查完成，均已是最新状态{tail}", level="ok")
            elif len(fails) == 1:
                self.app.post("toast", msg=f"{fails[0][0]}：{fails[0][1]}", level="error")
            else:
                # 多条失败通常是同一个原因（限流/断网），展示第一条即可
                self.app.post("toast", msg=f"{len(fails)} 个检查失败：{fails[0][1]}", level="error")

        def one(row: AppRow) -> None:
            repo = row.app["repo"]
            err: Exception | None = None
            with sem:
                self.app.post("state", repo=repo, status="checking")
                try:
                    self._check_one(row)
                except Exception as e:  # noqa: BLE001
                    err = e
                    self.app.post("state", repo=repo, status="error", error=str(e))
            finished(row.app.get("name", repo), err)

        for row in rows:
            threading.Thread(target=one, args=(row,), daemon=True).start()

    def recheck(self, app_cfg: dict) -> None:
        """某个软件操作完成后重新查一次版本（只查不下载）。"""
        row = self.rows.get(app_cfg.get("repo") or "")
        if not row:
            return
        self.app.post("state", repo=row.app["repo"], status="checking")

        def work() -> None:
            try:
                self._check_one(row)
            except Exception as e:  # noqa: BLE001
                self.app.post("state", repo=row.app["repo"], status="error", error=str(e))

        threading.Thread(target=work, daemon=True).start()

    def _check_one(self, row: AppRow) -> str:
        cfg = self.app.cfg
        app = row.app
        pre_on = bool(cfg.get("include_prerelease", False))
        # 一次拉全列表：要用来算最新版，也要留着给「选择版本」弹框用
        releases = fetch_releases(app["repo"], cfg.get("token", ""),
                                  cfg.get("proxy", ""), True, limit=30)
        if not releases:
            self.app.post("state", repo=app["repo"], status="error", error="这个仓库还没有发布版本")
            return "error"
        formal = [r for r in releases if not r.get("prerelease")]
        pre = [r for r in releases if r.get("prerelease")]
        pool = releases if pre_on else (formal or pre)
        latest = pool[0] if pool else None
        if latest is None:
            self.app.post("state", repo=app["repo"], status="error", error="没有找到正式版本")
            return "error"
        tag = tag_of(latest)
        asset = pick_asset(latest, app.get("asset_pattern", ""))
        cur, installed = installer.current_state(cfg, app)
        note = ""
        if not installed:
            status = "not_installed"
            if installer.is_scanned(app):
                note = "原目录不在了，按未安装"
        elif not cur:
            # 目录里有程序但认不出版本：没法判断新旧，就别硬说有更新
            status = "latest"
            note = ""
        elif is_newer(tag, cur):
            status = "update"
        else:
            status = "latest"
        # 只看正式版时：作者可能把新版本标成了 pre-release，另外本地装得比正式版新也不能当降级
        if not pre_on and installed:
            # 只按版本号比大小，避免 v2.0.0-beta.4 这种同号预发布被当成"更新"
            if cur and parse_version(cur) > parse_version(tag):
                note = f"本地 {cur} 更新"
            if pre:
                pre_tag = tag_of(pre[0])
                if pre_tag and parse_version(pre_tag) > parse_version(tag):
                    note = f"预发布 {pre_tag}"
        msg = ""
        if asset is None:
            msg = "该版本没有 Windows 安装包"
        self.app.post("state", repo=app["repo"], status=status, current=cur, latest=tag,
                      release=latest, asset=asset, error=msg, note=note,
                      installed=installed,
                      releases=[_slim(r) for r in releases])
        return status

    def check_watched(self, silent: bool = False) -> None:
        """只检查被特别关注的软件。"""
        watched = set(self.app.cfg.get("watched", []))
        rows = [r for r in self.rows.values()
                if r.app.get("repo") and r.app.get("repo") in watched]
        if not rows:
            if not silent:
                self.toast("还没有特别关注的软件，点顶部「特别关注」选几个", "warn")
            return
        if not silent:
            self.toast(f"正在检查 {len(rows)} 个特别关注的软件…")
        lock = threading.Lock()
        prog = {"left": len(rows), "upd": []}

        def one(row: AppRow) -> None:
            st = "error"
            try:
                st = self._check_one(row)
            except Exception as e:  # noqa: BLE001
                self.app.post("state", repo=row.app["repo"], status="error", error=str(e))
            with lock:
                if st == "update":
                    prog["upd"].append(row.app.get("name") or row.app["repo"])
                prog["left"] -= 1
                left = prog["left"]
                ups = list(prog["upd"])
            if left > 0:
                return
            if ups:
                names = "、".join(ups[:3]) + ("…" if len(ups) > 3 else "")
                if self.app.is_minimized():
                    # 窗口收起来了，用右下角浮窗提醒，别让用户错过
                    self.app.show_update_notify(ups)
                else:
                    self.app.post("toast", msg=f"{len(ups)} 个特别关注有更新：{names}",
                                  level="warn")
            elif not silent:
                self.app.post("toast", msg="特别关注的软件都是最新版本", level="ok")

        for row in rows:
            threading.Thread(target=one, args=(row,), daemon=True).start()

    def update_app_state(self, repo: str, **patch) -> None:
        row = self.rows.get(repo)
        if not row:
            return
        row.state.update(patch)
        row.refresh()
        self._apply_filter()

    # ---------- 安装 / 更新 ----------
    def do_install_or_update(self, row: AppRow) -> None:
        if self._busy:
            self.toast("已有下载任务在进行，请等待完成", "warn")
            return
        app = row.app
        st = row.state
        rels = st.get("releases") or []
        status = st.get("status")
        # 只有真的要装（下载安装 / 更新）才弹版本列表；检查更新只更新状态
        if status in ("update", "not_installed") and rels:
            self.open_version_picker(row)
            return
        # 已装但认不出版本：按钮是「选版本」，直接开列表
        if status == "latest" and st.get("installed") and not st.get("current") and rels:
            self.open_version_picker(row)
            return
        self.app.post("state", repo=app["repo"], status="checking")
        self.app.run_bg(lambda: self._check_one(row),
                        lambda res: self._after_check(row, res))

    def _after_check(self, row: AppRow, res) -> None:
        if isinstance(res, Exception):
            self.app.post("state", repo=row.app["repo"], status="error")
            self.toast(f"{row.app.get('name')}：{res}", "error")
            return
        if res == "error":
            self.toast(f"{row.app.get('name')}：检查失败，看看仓库地址或额度", "error")
            return
        name = row.app.get("name") or row.app.get("repo")
        if res == "update":
            self.toast(f"{name}：发现新版本，点「更新」可以选具体版本", "ok")
        elif res == "not_installed":
            self.toast(f"{name}：还没安装，点「下载安装」开始", "ok")
        else:
            self.toast(f"{name}：已经是最新版本", "ok")

    def open_version_picker(self, row: AppRow) -> None:
        """把所有发布过的版本列出来，选哪个装哪个。"""
        from .dialogs import VersionPickerDialog
        st = row.state
        rels = st.get("releases") or []
        cur = st.get("current") or ""
        VersionPickerDialog(
            self, row.app, row, rels, cur, default_tag="",
            on_pick=lambda rel, asset: self._start_install(row, rel, asset))

    def _start_install(self, row: AppRow, release: dict, asset: dict | None) -> None:
        if not asset:
            self.toast("这个版本没有 Windows 可用的安装包", "error")
            return
        app = row.app
        tag = tag_of(release)
        local = (app.get("local_dir") or "").strip()
        if local and Path(local).is_dir() and not app.get("inplace_ok"):
            from .dialogs import MessageModal
            bak = installer.app_paths(self.app.cfg, app)["backups"]
            text = (f"「{app.get('name')}」是你自己装在本地的那份：\n{local}\n\n"
                    f"更新会直接把 {tag} 解压覆盖到这个文件夹，旧版本整份备份到：\n{bak}\n\n"
                    "不会另外下载一份放到别的地方。更新前请先关掉该程序。")
            box: dict[str, Any] = {}

            def go() -> None:
                app["inplace_ok"] = True
                cfgmod.save_config(self.app.cfg)
                try:
                    box["d"].destroy()
                except (KeyError, tk.TclError):
                    pass
                self._start_install(row, release, asset)

            box["d"] = MessageModal(
                self, "就地更新", text,
                buttons=[("取消", lambda: box["d"].destroy(), "ghost"),
                         ("确认覆盖", go, "solid-danger")])
            return
        self._busy = True
        self._cancel.clear()
        self._speed = SpeedMeter()
        self.set_progress(True, f"正在下载 {app.get('name')} {tag} · {asset['name']}", 0.0)
        self.cancel_btn.grid()

        def work():
            def prog(got, total):
                ratio = (got / total) if total > 0 else 0
                self._speed.update(got)
                self.app.post("progress", visible=True,
                              text=f"正在下载 {app.get('name')} {tag} · {human_size(got)}"
                                   + (f" / {human_size(total)}" if total > 0 else ""),
                              ratio=ratio, speed=human_speed(self._speed.speed) + "  " +
                              self._speed.eta(got, total))
            return installer.install_release(self.app.cfg, app, release, asset,
                                             progress=prog, cancelled=self._cancel.is_set)

        self.app.run_bg(work, lambda res: self._after_install(row, res, tag, asset))

    def _after_install(self, row: AppRow, res, tag: str, asset: dict) -> None:
        self._busy = False
        self.cancel_btn.grid_remove()
        self.set_progress(False)
        if isinstance(res, Exception):
            self.toast(f"安装失败：{res}", "error")
            return
        if not res.ok:
            self.toast(res.message, "error")
            return
        cfg = self.app.cfg
        cur = installer.installed_tag(cfg, row.app)
        self.app.post("state", repo=row.app["repo"], status="latest", current=cur, latest=tag)
        # 装完再查一次，确认服务器上确实没有更新的版本
        self.recheck(row.app)
        self.sizes.pop(row.key, None)
        self.bak_cache.pop(row.key, None)
        self._load_sizes()
        if res.need_run_installer:
            from .dialogs import AskRunInstaller
            AskRunInstaller(self, row.app, res)

    def _cancel_download(self) -> None:
        self._cancel.set()
        self.toast("正在取消下载…", "warn")

    # ---------- 进度与提示 ----------
    def set_progress(self, visible: bool, text: str = "", ratio: float = 0.0, speed: str = "") -> None:
        self.progress_visible = visible
        self.progress_ratio = ratio
        if text:
            self.status_lbl.configure(text=text)
        self.speed_lbl.configure(text=speed)
        self._draw_progress()

    def toast(self, msg: str, level: str = "info") -> None:
        color = {"ok": self.p["accent"], "error": self.p["red"], "warn": self.p["orange"]}.get(
            level, self.p["text_muted"])
        self.status_lbl.configure(text=msg, fg=color)
        self._toast_seq = getattr(self, "_toast_seq", 0) + 1
        seq = self._toast_seq

        def reset():
            if seq == self._toast_seq:
                self.status_lbl.configure(text="就绪", fg=self.p["text_dim"])
        self.after(6000, reset)