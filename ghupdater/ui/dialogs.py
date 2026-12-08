"""对话框：添加软件、版本回滚、卸载确认、安装程序提示。"""
from __future__ import annotations

import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog
from typing import Any

from .. import config as cfgmod
from .. import installer, scanner, uninstaller
from ..github import (asset_kind, is_newer, parse_repo, pick_asset, tag_of,
                      verify_repo)
from . import theme
from .widgets import CheckBox, Entry, Pill, RoundedButton, ScrollFrame, draw_round_rect


def check_repo_async(page, repo: str, on_ok, on_fail, on_busy=None) -> None:
    """后台校验仓库，结果回主线程再动界面。"""
    cfg = page.app.cfg
    token = cfg.get("token") or ""
    proxy = cfg.get("proxy") or ""
    if on_busy:
        on_busy()

    def work():
        return verify_repo(repo, token, proxy)

    def done(res) -> None:
        if isinstance(res, Exception):
            on_fail(f"校验出错：{res}", {"retry": True})
            return
        ok, msg, info = res
        if ok:
            on_ok(info)
        else:
            on_fail(msg, info or {})

    page.app.run_bg(work, done)


class Modal(tk.Toplevel):
    def __init__(self, master, title: str, width: int = 460, height: int = 260):
        super().__init__(master)
        self._dlg_width = width   # 别用 _w：那是 tkinter 自己的窗口路径
        p = master.p if hasattr(master, "p") else theme.DARK
        self.p = p
        self.title(title)
        self.configure(bg=p["bg"])
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        self.grab_set()
        self.geometry(f"{width}x{height}")
        self.update_idletasks()
        try:
            px = master.winfo_toplevel().winfo_rootx()
            py = master.winfo_toplevel().winfo_rooty()
            w = master.winfo_toplevel().winfo_width()
            h = master.winfo_toplevel().winfo_height()
            self.geometry(f"+{px + (w - width) // 2}+{py + max(40, (h - height) // 2)}")
        except tk.TclError:
            pass
        self.bind("<Escape>", lambda _e: self.destroy())
        self.body = tk.Frame(self, bg=p["bg"])
        self.body.pack(fill="both", expand=True, padx=20, pady=18)

    def _title(self, text: str, color: str | None = None) -> None:
        tk.Label(self.body, text=text, bg=self.p["bg"], fg=color or self.p["text"],
                 font=theme.font(12, True), anchor="w").pack(fill="x")

    def _desc(self, text: str) -> None:
        # 换行宽度跟着弹框实际可用宽度走，写死容易把中文挤丢字
        wrap = max(240, getattr(self, "_dlg_width", 460) - 56)
        tk.Label(self.body, text=text, bg=self.p["bg"], fg=self.p["text_muted"],
                 font=theme.font(8), anchor="w", justify="left",
                 wraplength=wrap).pack(fill="x", pady=(6, 0))


class MessageModal(Modal):
    def __init__(self, master, title: str, text: str, buttons=None, danger: bool = False,
                 width: int = 440):
        # 按文本行数估算高度，避免长提示被裁掉
        lines = text.count("\n") + 1 + len(text) // 32
        height = max(210, 120 + lines * 24)
        super().__init__(master, title, width, height)
        self._title(title, self.p["red"] if danger else self.p["text"])
        self._desc(text)
        row = tk.Frame(self.body, bg=self.p["bg"])
        row.pack(side="bottom", fill="x", pady=(12, 0))
        for label, cmd, kind in (buttons or [("知道了", self.destroy, "primary")]):
            RoundedButton(row, label, cmd, width=88, kind=kind, palette=self.p,
                          parent_bg=self.p["bg"]).pack(side="right", padx=(8, 0))


class AddAppDialog(Modal):
    def __init__(self, page, app):
        super().__init__(page, "添加软件", 480, 400)
        self.page = page
        self.app_obj = app
        p = self.p
        self._title("添加一个 GitHub 软件")
        self._desc("支持 owner/repo、仓库链接，或 git@github.com:owner/repo.git")

        form = tk.Frame(self.body, bg=p["bg"])
        form.pack(fill="x", pady=(14, 0))
        form.grid_columnconfigure(1, weight=1)

        def field(row: int, label: str, placeholder: str, width: int = 30) -> Entry:
            tk.Label(form, text=label, bg=p["bg"], fg=p["text_muted"], font=theme.font(8),
                     anchor="w").grid(row=row, column=0, sticky="w", pady=6)
            e = Entry(form, p, placeholder=placeholder, width=width, parent_bg=p["bg"])
            e.grid(row=row, column=1, sticky="ew", padx=(10, 0), pady=6)
            return e

        self.repo_e = field(0, "仓库地址", "owner/repo")
        self.name_e = field(1, "显示名称", "留空则使用仓库名")
        self.rule_e = field(2, "安装包筛选", "可选：文件名包含的关键词，如 x64-portable")

        tk.Label(form, text="安装目录", bg=p["bg"], fg=p["text_muted"], font=theme.font(8),
                 anchor="w").grid(row=3, column=0, sticky="w", pady=6)
        dirrow = tk.Frame(form, bg=p["bg"])
        dirrow.grid(row=3, column=1, sticky="ew", padx=(10, 0), pady=6)
        dirrow.grid_columnconfigure(0, weight=1)
        self.dir_e = Entry(dirrow, p, placeholder=f"默认：{app.cfg['install_root']}\\软件名",
                           width=18, parent_bg=p["bg"])
        self.dir_e.grid(row=0, column=0, sticky="ew")
        RoundedButton(dirrow, "浏览", self._pick_dir, width=54, kind="ghost",
                      palette=p, parent_bg=p["bg"]).grid(row=0, column=1, padx=(6, 0))

        self.err = tk.Label(self.body, text="", bg=p["bg"], fg=p["red"], font=theme.font(8), anchor="w",
                            justify="left", wraplength=440)
        self.err.pack(fill="x", pady=(10, 0))

        row = tk.Frame(self.body, bg=p["bg"])
        row.pack(side="bottom", fill="x", pady=(8, 0))
        RoundedButton(row, "取消", self.destroy, width=76, kind="ghost", palette=p,
                      parent_bg=p["bg"]).pack(side="right", padx=(8, 0))
        self.btn_save = RoundedButton(row, "添加并检查", self._submit, width=100, kind="primary",
                                      palette=p, parent_bg=p["bg"], bold=True)
        self.btn_save.pack(side="right")
        self._force = False

        self.repo_e.entry.bind("<Return>", lambda _e: self._submit())
        self.after(120, lambda: self.repo_e.entry.focus_set())

    def _pick_dir(self) -> None:
        d = filedialog.askdirectory(parent=self, initialdir=self.app_obj.cfg["install_root"])
        if d:
            self.dir_e.set(d)

    def _submit(self) -> None:
        raw = self.repo_e.get()
        try:
            repo = parse_repo(raw)
        except ValueError as e:
            self.err.configure(text=str(e))
            return
        if any((a.get("repo") or "").lower() == repo.lower() for a in self.app_obj.cfg["apps"]):
            self.err.configure(text="这个仓库已经在列表里了")
            return

        def save(_info=None) -> None:
            name = self.name_e.get() or repo.split("/")[-1]
            item = {
                "repo": repo, "name": name,
                "asset_pattern": self.rule_e.get(),
                "install_dir": self.dir_e.get(),
                "source": "manual",
            }
            self.app_obj.cfg["apps"].append(item)
            cfgmod.save_config(self.app_obj.cfg)
            self.page.reload()
            self.destroy()
            row = self.page.rows.get(repo)
            if row:
                self.page.app.post("state", repo=repo, status="checking")
                self.page.app.run_bg(lambda: self.page._check_one(row), lambda res: None)

        if self._force:
            save()
            return

        def busy() -> None:
            self.btn_save.set_enabled(False)
            self.btn_save.set_text("校验中…")
            self.err.configure(text=f"正在向 GitHub 确认 {repo} …", fg=self.p["text_muted"])

        def fail(msg: str, info: dict | None = None) -> None:
            self.btn_save.set_enabled(True)
            retry = bool((info or {}).get("retry"))
            self.btn_save.set_text("重试" if retry else "仍然保存")
            self._force = not retry
            self.err.configure(text=msg, fg=self.p["red"])

        check_repo_async(self.page, repo, save, fail, busy)


class RepoDialog(Modal):
    """给扫描进来、没有仓库地址的条目补一个 owner/repo。"""

    def __init__(self, page, app_cfg, row):
        if hasattr(app_cfg, "cfg"):
            app_cfg = app_cfg.cfg
        super().__init__(page, "添加仓库地址", 500, 336)
        self.page, self.app_cfg, self.row = page, app_cfg, row
        self._force = False
        p = self.p
        self._title(f"给「{app_cfg.get('name')}」填仓库地址")
        self._desc("本地扫描只能拿到软件名，拿不到 GitHub 仓库。"
                   "在浏览器打开该项目主页，地址栏里 owner/repo 这段复制过来即可。")

        form = tk.Frame(self.body, bg=p["bg"])
        form.pack(fill="x", pady=(16, 0))
        form.grid_columnconfigure(1, weight=1)
        tk.Label(form, text="仓库地址", bg=p["bg"], fg=p["text_muted"], font=theme.font(8),
                 anchor="w").grid(row=0, column=0, sticky="w")
        self.repo_e = Entry(form, p, placeholder="owner/repo", width=30, parent_bg=p["bg"])
        self.repo_e.grid(row=0, column=1, sticky="ew", padx=(10, 0))
        self.repo_e.entry.bind("<Return>", lambda _e: self._submit())

        self.err = tk.Label(self.body, text="", bg=p["bg"], fg=p["red"], font=theme.font(8),
                            anchor="w", justify="left", wraplength=440)
        self.err.pack(fill="x", pady=(10, 0))

        self.link = tk.Label(self.body, text="", bg=p["bg"], fg=p["blue"], font=theme.font(8),
                             anchor="w", cursor="hand2")
        self.link.bind("<Button-1>", self._open_repo_page)

        footer = tk.Frame(self.body, bg=p["bg"])
        footer.pack(side="bottom", fill="x", pady=(8, 0))
        RoundedButton(footer, "取消", self.destroy, width=76, kind="ghost", palette=p,
                      parent_bg=p["bg"]).pack(side="right", padx=(8, 0))
        self.btn_save = RoundedButton(footer, "检查并保存", self._submit, width=100, kind="primary",
                                      palette=p, parent_bg=p["bg"], bold=True)
        self.btn_save.pack(side="right")
        self.after(120, lambda: self.repo_e.entry.focus_set())

    def _open_repo_page(self, _e=None) -> None:
        try:
            repo = parse_repo(self.repo_e.get())
        except ValueError:
            repo = ""
        if repo:
            webbrowser.open(f"https://github.com/{repo}")

    def _submit(self) -> None:
        try:
            repo = parse_repo(self.repo_e.get())
        except ValueError as e:
            self.err.configure(text=str(e))
            return
        taken = [a for a in self.page.app.cfg["apps"]
                 if a is not self.app_cfg and (a.get("repo") or "").lower() == repo.lower()]
        if taken:
            self.err.configure(text=f"仓库 {repo} 已经被「{taken[0].get('name')}」占用")
            return

        def save(_info=None) -> None:
            self.app_cfg["repo"] = repo
            if not self.app_cfg.get("name"):
                self.app_cfg["name"] = repo.split("/")[-1]
            cfgmod.save_config(self.page.app.cfg)
            self.page.reload()
            self.destroy()
            self.page.recheck(self.app_cfg)
            self.page.toast(f"已绑定 {repo}，正在检查版本…", "ok")

        if self._force:
            save()
            return

        def busy() -> None:
            self.btn_save.set_enabled(False)
            self.btn_save.set_text("校验中…")
            self.link.configure(text="")
            self.err.configure(text=f"正在向 GitHub 确认 {repo} …", fg=self.p["text_muted"])

        def fail(msg: str, info: dict | None = None) -> None:
            self.btn_save.set_enabled(True)
            retry = bool((info or {}).get("retry"))
            self.btn_save.set_text("重试" if retry else "仍然保存")
            self._force = not retry
            self.err.configure(text=msg, fg=self.p["red"])
            if not retry:
                self.link.configure(text=f"在浏览器打开 github.com/{repo}")
                self.link.pack(fill="x", pady=(6, 0))
            else:
                self.link.configure(text="")

        check_repo_async(self.page, repo, save, fail, busy)


class WatchedDialog(Modal):
    """勾选需要后台定时跟踪的软件。"""

    def __init__(self, page, app):
        super().__init__(page, "特别关注", 560, 520)
        self.page = page
        self.app = app
        p = self.p
        self.vars: dict[str, tk.BooleanVar] = {}

        self._title("选择要特别关注的软件")
        hours = app.cfg.get("watch_interval_hours", 3)
        self._desc(f"勾中的软件会在后台每隔 {hours} 小时自动查一次版本，有更新会提醒你。"
                   "没填仓库地址的软件查不了，先补上仓库再来。")

        # 先放底部元素，最后再放可滚动的列表，否则列表会把按钮挤成一条线
        footer = tk.Frame(self.body, bg=p["bg"])
        footer.pack(side="bottom", fill="x", pady=(10, 0))
        RoundedButton(footer, "取消", self.destroy, width=72, kind="ghost", palette=p,
                      parent_bg=p["bg"]).pack(side="right", padx=(8, 0))
        RoundedButton(footer, "保存", self._save, width=88, kind="primary", palette=p,
                      parent_bg=p["bg"], bold=True).pack(side="right")

        self.count_lb = tk.Label(self.body, text="", bg=p["bg"], fg=p["text_muted"],
                                 font=theme.font(8), anchor="w")
        self.count_lb.pack(side="bottom", fill="x", pady=(10, 0))

        self.scroll = ScrollFrame(self.body, p)
        self.scroll.pack(fill="both", expand=True, pady=(14, 0))

        watched = set(app.cfg.get("watched", []))
        apps = app.cfg.get("apps", [])
        if not apps:
            tk.Label(self.scroll.inner, text="软件库还是空的，先添加几个软件吧",
                     bg=p["bg"], fg=p["text_muted"], font=theme.font(9)).pack(pady=40)
        for a in apps:
            repo = a.get("repo") or ""
            row = tk.Frame(self.scroll.inner, bg=p["bg"])
            row.pack(fill="x", pady=1)
            var = tk.BooleanVar(value=repo in watched)
            cb = CheckBox(row, var, p, p["bg"], command=self._count,
                          disabled=not repo)
            cb.pack(side="left", padx=(2, 8), pady=6)
            if repo:
                self.vars[repo] = var
            tk.Label(row, text=a.get("name") or repo or "未命名", bg=p["bg"],
                     fg=p["text"] if repo else p["text_muted"],
                     font=theme.font(9), anchor="w").pack(side="left")
            tag, color = (repo, p["text_dim"]) if repo else ("未填仓库，无法关注", p["orange"])
            tk.Label(row, text=tag, bg=p["bg"], fg=color, font=theme.font(8),
                     anchor="e").pack(side="right", padx=(8, 6))

        self._count()

    def _count(self) -> None:
        n = sum(1 for v in self.vars.values() if v.get())
        self.count_lb.configure(text=f"已选 {n} 个 · 后台每 {self.app.cfg.get('watch_interval_hours', 3)} 小时查一次")

    def _save(self) -> None:
        picked = [repo for repo, v in self.vars.items() if v.get()]
        cfg = self.app.cfg
        cfg["watched"] = picked
        cfgmod.save_config(cfg)
        self.destroy()
        self.page._apply_filter()
        if picked:
            hours = cfg.get("watch_interval_hours", 3)
            self.page.toast(f"已关注 {len(picked)} 个软件，每 {hours} 小时自动检查一次", "ok")
            self.page.check_watched()
        else:
            self.page.toast("已取消全部特别关注", "ok")


class CloseConfirmDialog(Modal):
    """关窗时问：最小化还是退出，可记住。"""

    def __init__(self, app):
        super().__init__(app, "关闭窗口", 420, 260)
        self.app_obj = app
        p = self.p
        self._title("要退出还是最小化？")
        self._desc("最小化后程序还在后台运行，特别关注的软件仍会按时检查更新。")

        self.remember = tk.BooleanVar(value=False)
        cb = CheckBox(self.body, self.remember, p, p["bg"],
                      text="记住我的选择，下次不再询问", font_size=8,
                      fg=p["text_muted"])
        cb.pack(anchor="w", pady=(16, 0))
        tk.Label(self.body, text="（之后可在「设置 → 行为 → 关闭窗口时」修改）",
                 bg=p["bg"], fg=p["text_dim"], font=theme.font(7), anchor="w").pack(fill="x")

        row = tk.Frame(self.body, bg=p["bg"])
        row.pack(side="bottom", fill="x", pady=(10, 0))
        RoundedButton(row, "取消", self.destroy, width=72, kind="ghost", palette=p,
                      parent_bg=p["bg"]).pack(side="right", padx=(8, 0))
        RoundedButton(row, "退出程序", self._exit, width=92, kind="danger", palette=p,
                      parent_bg=p["bg"]).pack(side="right", padx=(8, 0))
        RoundedButton(row, "最小化", self._minimize, width=92, kind="primary", palette=p,
                      parent_bg=p["bg"], bold=True).pack(side="right")

    def _remember(self, action: str) -> None:
        if self.remember.get():
            self.app_obj.cfg["close_action"] = action
            cfgmod.save_config(self.app_obj.cfg)

    def _minimize(self) -> None:
        self._remember("minimize")
        self.destroy()
        self.app_obj.iconify()

    def _exit(self) -> None:
        self._remember("exit")
        self.destroy()
        self.app_obj.quit_app()


class TokenHelpDialog(Modal):
    """GitHub Token 获取步骤。"""

    STEPS = [
        ("1", "打开 GitHub，点右上角头像 → Settings"),
        ("2", "左侧拉到最下面，点 Developer settings"),
        ("3", "点 Personal access tokens → Tokens (classic)"),
        ("4", "点右上角 Generate new token → Generate new token (classic)"),
        ("5", "Note 随便填，比如「GitHub 软件管家」；Expiration 选 90 days 或 No expiration"),
        ("6", "Scopes（权限）一个都不用勾，只要读公开仓库就够了"),
        ("7", "拉到底点 Generate token，把 ghp_ 开头的那串复制下来——它只显示这一次"),
        ("8", "回到本工具「设置 → 网络」，粘进 GitHub Token 输入框，点一下别处就自动保存"),
    ]

    def __init__(self, page):
        super().__init__(page, "如何获取 GitHub Token", 620, 600)
        p = self.p
        self._title("获取一个 GitHub Token")
        self._desc("不填也能用，但匿名接口每小时只有 60 次，软件一多就会撞限流。"
                   "填了之后是 5000 次/小时，基本用不完。")

        box = tk.Frame(self.body, bg=p["card"], highlightthickness=1,
                       highlightbackground=p["border"])
        box.pack(fill="both", expand=True, pady=(14, 0))

        for num, text in self.STEPS:
            row = tk.Frame(box, bg=p["card"])
            row.pack(fill="x", padx=14, pady=5)
            cv = tk.Canvas(row, width=18, height=18, bg=p["card"], highlightthickness=0, bd=0)
            cv.pack(side="left", padx=(0, 10))
            cv.create_oval(1, 1, 17, 17, fill=p["accent_soft"], outline=p["accent_soft"])
            cv.create_text(9, 9, text=num, fill=p["accent"], font=theme.font(7, True))
            tk.Label(row, text=text, bg=p["card"], fg=p["text"], font=theme.font(9),
                     anchor="w", justify="left", wraplength=500).pack(side="left", fill="x")

        tips = tk.Frame(self.body, bg=p["bg"])
        tips.pack(fill="x", pady=(12, 0))
        tk.Label(tips, text="· 勾选任何权限都是多余的，只读公开仓库不需要授权\n"
                            "· Token 明文存在本机 config.json，别把配置文件发给别人\n"
                            "· 万一泄露，回到同一个页面点 Delete 删掉再生成一个",
                 bg=p["bg"], fg=p["text_dim"], font=theme.font(8), anchor="w",
                 justify="left").pack(fill="x")

        footer = tk.Frame(self.body, bg=p["bg"])
        footer.pack(side="bottom", fill="x", pady=(12, 0))
        RoundedButton(footer, "关闭", self.destroy, width=76, kind="ghost", palette=p,
                      parent_bg=p["bg"]).pack(side="right", padx=(8, 0))
        RoundedButton(footer, "打开 GitHub 页面", self._open_page, width=132, kind="primary",
                      palette=p, parent_bg=p["bg"], bold=True).pack(side="right")

    def _open_page(self) -> None:
        webbrowser.open("https://github.com/settings/tokens/new")


class VersionPickerDialog(Modal):
    """列出仓库发布过的所有版本，选哪个就装哪个。"""

    def __init__(self, page, app_cfg, row, releases, current: str = "",
                 default_tag: str = "", on_pick=None):
        super().__init__(page, "选择版本", 580, 500)
        self.page, self.app_cfg, self.row = page, app_cfg, row
        self.on_pick = on_pick
        self.current = current or ""
        self.pattern = (app_cfg.get("asset_pattern") or "")
        self.items: list[dict[str, Any]] = []
        self.sel = -1
        self.row_widgets: list[dict[str, Any]] = []
        p = self.p

        self._title(f"选择要安装的版本 · {app_cfg.get('name')}")
        self._desc(f"当前已装 {self.current or '（未装）'}；下面是这个仓库发布过的全部版本，"
                   "橙色是预发布版，没提供 Windows 安装包的版本不能选。")

        footer = tk.Frame(self.body, bg=p["bg"])
        footer.pack(side="bottom", fill="x", pady=(12, 0))
        self.info_lb = tk.Label(footer, text="", bg=p["bg"], fg=p["text_muted"],
                                font=theme.font(8), anchor="w")
        self.info_lb.pack(side="left")
        self.ok_btn = RoundedButton(footer, "安装此版本", self._confirm, width=104,
                                    kind="primary", palette=p, parent_bg=p["bg"],
                                    font_size=9, bold=True)
        self.ok_btn.pack(side="right")
        self.ok_btn.set_enabled(False)
        self.note_btn = RoundedButton(footer, "发布说明", self._open_notes, width=76,
                                      kind="ghost", palette=p, parent_bg=p["bg"],
                                      font_size=9)
        self.note_btn.pack(side="right", padx=(0, 8))
        RoundedButton(footer, "取消", self.destroy, width=72, kind="ghost", palette=p,
                      parent_bg=p["bg"], font_size=9).pack(side="right", padx=(0, 8))

        self.scroll = ScrollFrame(self.body, p)
        self.scroll.pack(fill="both", expand=True, pady=(12, 0))

        for r in releases:
            tag = str(r.get("tag_name") or r.get("name") or "").strip()
            if not tag:
                continue
            asset = pick_asset(r, self.pattern)
            self.items.append({
                "release": r, "tag": tag, "asset": asset,
                "pre": bool(r.get("prerelease")),
                "current": tag == self.current,
                "date": str(r.get("published_at") or "")[:10],
            })
        if not self.items:
            tk.Label(self.scroll.inner, text="这个仓库还没有发布过版本",
                     bg=p["bg"], fg=p["text_muted"], font=theme.font(9)).pack(pady=40)
        self._render()

        idx = next((i for i, it in enumerate(self.items) if it["tag"] == default_tag
                    and it["asset"]), -1)
        if idx < 0:
            idx = self._default_index()
        self._select(idx)

    def _default_index(self) -> int:
        """默认选最新那个能装的；已经装了就退回选当前版本。"""
        usable = [(i, it) for i, it in enumerate(self.items) if it["asset"]]
        if not usable:
            return -1
        if self.current:
            newer = [(i, it) for i, it in usable if is_newer(it["tag"], self.current)]
            if newer:
                return newer[0][0]
            same = [i for i, it in usable if it["current"]]
            if same:
                return same[0]
        return usable[0][0]

    def _open_notes(self) -> None:
        if self.sel < 0:
            return
        url = self.items[self.sel]["release"].get("html_url") or ""
        if url:
            webbrowser.open(url)
        else:
            self.page.toast("这个版本没有可打开的发布页面", "warn")

    # ---------- 绘制 ----------
    def _render(self) -> None:
        p = self.p
        for w in self.scroll.inner.winfo_children():
            w.destroy()
        self.row_widgets.clear()
        for i, it in enumerate(self.items):
            usable = it["asset"] is not None
            row = tk.Frame(self.scroll.inner, bg=p["bg"])
            row.pack(fill="x", pady=1)
            bar = tk.Frame(row, width=3, bg=p["bg"])
            bar.pack(side="left", fill="y")
            inner = tk.Frame(row, bg=p["bg"])
            inner.pack(side="left", fill="x", expand=True, padx=(10, 6), pady=6)

            left = tk.Frame(inner, bg=p["bg"])
            left.pack(side="left", fill="x", expand=True)
            tag_lb = tk.Label(left, text=it["tag"], bg=p["bg"],
                              fg=p["text"] if usable else p["text_muted"],
                              font=theme.font(10, True), anchor="w")
            tag_lb.pack(anchor="w")

            meta = tk.Frame(left, bg=p["bg"])
            meta.pack(anchor="w", pady=(2, 0))
            bits = []
            if it["pre"]:
                bits.append("预发布")
            if it["current"]:
                bits.append("当前已装")
            if it["date"]:
                bits.append(it["date"])
            if not usable:
                bits.append("没有 Windows 安装包")
            hint = tk.Label(meta, text="  ·  ".join(bits), bg=p["bg"],
                            fg=p["orange"] if it["pre"] else p["text_muted"],
                            font=theme.font(8), anchor="w")
            hint.pack(side="left")

            size_lb = tk.Label(inner, text=self._size_text(it), bg=p["bg"],
                               fg=p["text_dim"] if usable else p["text_muted"],
                               font=theme.font(8), anchor="e")
            size_lb.pack(side="right")

            widgets = {"row": row, "bar": bar, "inner": inner,
                       "labels": [tag_lb, hint, size_lb], "meta": meta}
            self.row_widgets.append(widgets)
            if usable:
                for w in (row, inner, left, meta, size_lb):
                    w.bind("<Button-1>", lambda _e, k=i: self._select(k))
                for t in (tag_lb, hint):
                    t.bind("<Button-1>", lambda _e, k=i: self._select(k))
                row.configure(cursor="hand2")
            else:
                row.configure(cursor="arrow")

    def _size_text(self, it: dict) -> str:
        a = it["asset"]
        if not a:
            return "—"
        n = a.get("size") or 0
        return f"{n / 1048576:.1f} MB" if n else ""

    def _select(self, idx: int) -> None:
        if idx < 0 or idx >= len(self.items) or not self.items[idx]["asset"]:
            return
        p = self.p
        for i, w in enumerate(self.row_widgets):
            on = i == idx
            bg = p["card_hover"] if on else p["bg"]
            for key in ("row", "inner", "meta"):
                w[key].configure(bg=bg)
            for lb in w["labels"]:
                lb.configure(bg=bg)
            w["bar"].configure(bg=p["accent"] if on else p["bg"])
        self.sel = idx
        it = self.items[idx]
        downgrade = bool(self.current) and it["tag"] != self.current and \
            not is_newer(it["tag"], self.current)
        self.ok_btn.set_text("降级到此版本" if downgrade else "安装此版本")
        self.ok_btn.set_enabled(True)
        kind = "安装包" if asset_kind(it["asset"].get("name", "")) == "installer" else "便携包"
        self.info_lb.configure(
            text=f"{it['asset'].get('name', '')}  ·  {kind}")
        self.note_btn.set_enabled(bool(it["release"].get("html_url")))

    # ---------- 确认 ----------
    def _confirm(self) -> None:
        if self.sel < 0:
            return
        it = self.items[self.sel]
        if not it["asset"]:
            self.page.toast("这个版本没有 Windows 安装包", "error")
            return
        rel, asset = it["release"], it["asset"]
        self.destroy()
        if self.on_pick:
            self.on_pick(rel, asset)


class RollbackDialog(Modal):
    def __init__(self, page, app_cfg, row, backups):
        # 兼容误传 App 实例的情况：第二个参数本应是单个软件的配置字典
        if hasattr(app_cfg, "cfg"):
            app_cfg = app_cfg.cfg
        super().__init__(page, "回滚版本", 520, 400)
        self.page, self.app_cfg, self.row = page, app_cfg, row
        p = self.p
        self._title(f"选择要回滚的版本 · {app_cfg.get('name')}")
        self._desc("回滚会把当前版本留档，之后还能再切回来。")

        wrap = tk.Frame(self.body, bg=p["bg"])
        wrap.pack(fill="both", expand=True, pady=(12, 0))
        self.listbox = tk.Listbox(wrap, bg=p["card"], fg=p["text"], selectbackground=p["accent_soft"],
                                  selectforeground=p["text"], relief="flat", bd=0,
                                  highlightthickness=1, highlightbackground=p["border"],
                                  font=theme.font(9), activestyle="none")
        self.listbox.pack(fill="both", expand=True)
        self.items = backups
        for b in backups:
            kind = "安装包" if b["kind"] == "installer" else "便携版"
            size = f"{b['size'] / 1048576:.1f} MB" if b["size"] else "--"
            self.listbox.insert("end", f"  {b['tag']}    {kind}    {size}")
        if backups:
            self.listbox.selection_set(0)

        row2 = tk.Frame(self.body, bg=p["bg"])
        row2.pack(side="bottom", fill="x", pady=(12, 0))
        RoundedButton(row2, "取消", self.destroy, width=76, kind="ghost", palette=p,
                      parent_bg=p["bg"]).pack(side="right", padx=(8, 0))
        RoundedButton(row2, "回滚到此版本", self._do, width=110, kind="primary", palette=p,
                      parent_bg=p["bg"], bold=True).pack(side="right")

    def _do(self) -> None:
        sel = self.listbox.curselection()
        if not sel:
            return
        b = self.items[sel[0]]
        tag = b["tag"]
        self.destroy()
        self.page.toast(f"正在回滚到 {tag}…")

        def work():
            return installer.rollback(self.page.app.cfg, self.app_cfg, tag)

        self.page.app.run_bg(work, self._done)

    def _done(self, res) -> None:
        if isinstance(res, Exception) or not res.ok:
            self.page.toast(f"回滚失败：{res if isinstance(res, Exception) else res.message}", "error")
            return
        cur = installer.installed_tag(self.page.app.cfg, self.app_cfg)
        self.page.bak_cache.pop(self.row.key, None)
        self.page.sizes.pop(self.row.key, None)
        self.page.app.post("state", repo=self.app_cfg["repo"], status="latest", current=cur)
        self.page.recheck(self.app_cfg)
        self.page.toast(res.message, "ok")
        if res.need_run_installer and res.installer_path:
            AskRunInstaller(self.page, self.app_cfg, res)


class UninstallDialog(Modal):
    """卸载确认：清单 + 两道确认。第二道用红按钮。"""

    def __init__(self, page, app_cfg, row):
        # 兼容误传 App 实例的情况：第二个参数本应是单个软件的配置字典
        if hasattr(app_cfg, "cfg"):
            app_cfg = app_cfg.cfg
        super().__init__(page, "卸载软件", 560, 470)
        self.page, self.app_cfg, self.row = page, app_cfg, row
        p = self.p
        self.plan: uninstaller.UninstallPlan | None = None
        self.opts = {"registry": tk.BooleanVar(value=True),
                     "shortcuts": tk.BooleanVar(value=True),
                     "cache": tk.BooleanVar(value=True)}

        header = tk.Frame(self.body, bg=p["bg"])
        header.pack(fill="x")
        dot = tk.Canvas(header, width=22, height=22, bg=p["bg"], highlightthickness=0, bd=0)
        dot.pack(side="left")
        dot.create_oval(2, 2, 20, 20, fill=p["red_soft"], outline=p["red_soft"])
        dot.create_text(11, 11, text="!", fill=p["red"], font=theme.font(10, True))
        tk.Label(header, text=f"卸载 {app_cfg.get('name')}", bg=p["bg"], fg=p["text"],
                 font=theme.font(12, True)).pack(side="left", padx=(8, 0))

        tk.Label(self.body,
                 text="将从你的计算机移除该软件的程序文件、注册表项和快捷方式。\n此操作不可撤销，正在使用的配置请先备份。",
                 bg=p["bg"], fg=p["text_muted"], font=theme.font(8), justify="left",
                 anchor="w").pack(fill="x", pady=(10, 12))

        self.list_box = tk.Frame(self.body, bg=p["card"], highlightthickness=1,
                                 highlightbackground=p["border"])
        self.list_box.pack(fill="x")
        tk.Label(self.list_box, text="正在扫描本地文件和注册表…", bg=p["card"], fg=p["text_muted"],
                 font=theme.font(8), anchor="w").pack(fill="x", padx=12, pady=14)

        self.hint = tk.Label(self.body, text="卸载前会自动导出相关注册表备份，可在「关于 → 备份」里还原。",
                             bg=p["blue_soft"], fg=p["blue"], font=theme.font(8),
                             anchor="w", justify="left", wraplength=500, padx=10, pady=6)
        self.hint.pack(fill="x", pady=(10, 0))

        btns = tk.Frame(self.body, bg=p["bg"])
        btns.pack(side="bottom", fill="x", pady=(12, 0))
        RoundedButton(btns, "取消", self.destroy, width=76, kind="ghost", palette=p,
                      parent_bg=p["bg"]).pack(side="right", padx=(8, 0))
        self.soft_btn = RoundedButton(btns, "仅删除程序文件", self._soft, width=118, kind="ghost",
                                      palette=p, parent_bg=p["bg"])
        self.soft_btn.pack(side="right", padx=(8, 0))
        self.hard_btn = RoundedButton(btns, "彻底卸载", self._hard, width=96, kind="solid-danger",
                                      palette=p, parent_bg=p["bg"], bold=True)
        self.hard_btn.pack(side="right")
        self.hard_btn.set_enabled(False)
        self.soft_btn.set_enabled(False)

        page.app.run_bg(lambda: uninstaller.build_plan(page.app.cfg, app_cfg), self._scanned)

    def _scanned(self, plan) -> None:
        if isinstance(plan, Exception):
            self.hint.configure(text=f"扫描失败：{plan}", bg=self.p["red_soft"], fg=self.p["red"])
            return
        self.plan = plan
        p = self.p
        for w in self.list_box.winfo_children():
            w.destroy()
        rows = plan.summary()
        for label, detail in rows:
            r = tk.Frame(self.list_box, bg=p["card"])
            r.pack(fill="x", padx=12, pady=5)
            tk.Label(r, text=label, bg=p["card"], fg=p["text"], font=theme.font(9),
                     width=10, anchor="w").pack(side="left")
            tk.Label(r, text=detail, bg=p["card"], fg=p["text_muted"], font=theme.font(8),
                     anchor="w", justify="left", wraplength=380).pack(side="left", fill="x", expand=True)

        checks = tk.Frame(self.list_box, bg=p["card"])
        checks.pack(fill="x", padx=12, pady=(6, 10))
        for key, label in (("registry", "清理注册表项"), ("shortcuts", "删除快捷方式"), ("cache", "删除配置与缓存")):
            cb = CheckBox(checks, self.opts[key], p, p["card"], text=label,
                          font_size=8, fg=p["text_muted"])
            cb.pack(side="left", padx=(0, 14))
        if plan.warnings:
            self.hint.configure(text="；".join(plan.warnings) + "。卸载前仍会自动备份注册表。",
                                bg=p["orange_soft"], fg=p["orange"])
        self.hard_btn.set_enabled(True)
        self.soft_btn.set_enabled(True)

    def _soft(self) -> None:
        self._execute(full=False)

    def _hard(self) -> None:
        # 第二道确认
        MessageModal(
            self, "最后确认",
            f"即将彻底卸载「{self.app_cfg.get('name')}」。\n"
            "程序文件、注册表项、快捷方式会被移除。\n确定继续吗？",
            buttons=[("取消", lambda: None, "ghost"), ("确定卸载", self._confirmed_hard, "solid-danger")],
            danger=True,
        )

    def _confirmed_hard(self) -> None:
        self._execute(full=True)

    def _execute(self, full: bool) -> None:
        if not self.plan:
            return
        plan = self.plan
        if not full:
            plan.entries = []          # 只删文件，不动注册表
            plan.shortcuts = []
            plan.dirs = []
        elif not self.opts["registry"].get():
            plan.entries = []
        if not full or not self.opts["shortcuts"].get():
            plan.shortcuts = []
        if not full or not self.opts["cache"].get():
            plan.dirs = []
        self.destroy()
        self.page.toast("正在卸载，请稍候…（如弹出官方卸载程序请按提示完成）")

        def work():
            return uninstaller.execute_plan(plan, run_official=full,
                                            cb=lambda m: self.page.app.post("toast", msg=m))

        self.page.app.run_bg(work, self._done)

    def _done(self, res) -> None:
        if isinstance(res, Exception):
            MessageModal(self.page, "卸载失败", f"执行过程中出错：\n{res}", danger=True)
            return
        self.page.reload()
        # 体积缓存作废，重新量
        self.page.sizes.pop(self.row.key if self.row else "", None)
        self.page._load_sizes()
        if res.get("ok"):
            # 卸载完再查一次：有仓库地址的会刷新成「未安装」
            self.page.recheck(self.app_cfg)
            MessageModal(self.page, "卸载完成",
                         f"「{res.get('app')}」已移除。\n"
                         f"注册表备份 {len(res.get('reg_backup', []))} 份，可在「关于 → 备份」还原。")
        else:
            errs = "\n".join(res.get("errors", [])[:5])
            if "已中止卸载" in errs:
                # 备份没成功时程序会主动停下，此时什么都没删
                MessageModal(self.page, "卸载未执行",
                             "为安全起见本次没有删除任何东西：\n"
                             f"{errs}\n\n"
                             "可以在「关于 → 备份」查看已有的备份；若反复出现，"
                             "尝试用管理员身份运行程序。", danger=True)
            elif not res.get("steps"):
                MessageModal(self.page, "卸载失败",
                             f"没有完成任何清理：\n{errs}", danger=True)
            else:
                MessageModal(self.page, "部分项目未能清理",
                             f"已完成大部分清理，以下项目需要手动处理：\n{errs}", danger=True)


class AskRunInstaller(Modal):
    def __init__(self, page, app_cfg, res):
        super().__init__(page, "安装包已就绪", 480, 250)
        self.page = page
        self.path = res.installer_path
        self._title("安装包已下载")
        warn = "；".join(res.warnings) if res.warnings else ""
        self._desc(f"文件位置：\n{self.path}\n\n{warn}")
        row = tk.Frame(self.body, bg=self.p["bg"])
        row.pack(side="bottom", fill="x", pady=(10, 0))
        RoundedButton(row, "稍后", self.destroy, width=72, kind="ghost", palette=self.p,
                      parent_bg=self.p["bg"]).pack(side="right", padx=(8, 0))
        RoundedButton(row, "运行安装程序", self._run, width=110, kind="primary", palette=self.p,
                      parent_bg=self.p["bg"], bold=True).pack(side="right")

    def _run(self) -> None:
        ok, msg = installer.run_installer(self.path)
        self.page.toast(msg, "ok" if ok else "error")
        self.destroy()

class ScanDialog(Modal):
    """扫描注册表里已安装的软件，把能识别 GitHub 仓库的加入软件库。"""

    def __init__(self, page, app):
        super().__init__(page, "扫描本地软件", 660, 620)
        self.page = page
        self.app = app
        self.cands: list = []
        self.checks: dict[str, tuple] = {}
        self.mode = "github"

        self._title("扫描本机已安装的软件")
        self._desc("从注册表读取程序清单，能识别出 GitHub 仓库的直接加入管理。"
                   "绿色版 / 便携软件不写注册表，用「扫描文件夹…」选它的所在目录即可。")

        chips = tk.Frame(self.body, bg=self.p["bg"])
        chips.pack(fill="x", pady=(12, 8))
        self.chip_widgets = {}
        for key, label in (("github", "已识别仓库的"), ("all", "全部已安装")):
            lb = tk.Label(chips, text=label, bg=self.p["bg"], fg=self.p["text_muted"],
                          font=theme.font(8), padx=10, pady=4, cursor="hand2")
            lb.pack(side="left", padx=(0, 6))
            lb.bind("<Button-1>", lambda _e, k=key: self.set_mode(k))
            self.chip_widgets[key] = lb

        footer = tk.Frame(self.body, bg=self.p["bg"])
        footer.pack(side="bottom", fill="x", pady=(12, 0))
        self.count_lb = tk.Label(footer, text="正在扫描…", bg=self.p["bg"],
                                 fg=self.p["text_muted"], font=theme.font(8))
        self.count_lb.pack(side="left")
        self.btn_folder = RoundedButton(footer, "扫描文件夹…", self._pick_folder, width=96,
                                        kind="ghost", palette=self.p, parent_bg=self.p["bg"],
                                        font_size=9)
        self.btn_folder.pack(side="right", padx=(0, 8))
        self.btn_add = RoundedButton(footer, "添加所选", self._add, width=96, kind="primary",
                                     palette=self.p, parent_bg=self.p["bg"], font_size=9,
                                     bold=True)
        self.btn_add.pack(side="right")
        RoundedButton(footer, "取消", self.destroy, width=72, kind="ghost", palette=self.p,
                      parent_bg=self.p["bg"], font_size=9).pack(side="right", padx=(0, 8))

        self.scroll = ScrollFrame(self.body, self.p)
        self.scroll.pack(fill="both", expand=True)
        self._set_mode_style()
        self.app.run_bg(self._scan, self._loaded)

    # ---------- 数据 ----------
    def _scan(self):
        root = Path(self.app.cfg.get("install_root") or str(Path.home() / "Apps"))
        apps = self.app.cfg.get("apps", [])
        known = {a.get("repo", "") for a in apps}
        names = {a.get("name", "") for a in apps}
        return scanner.scan_local(root, known, names)

    def _loaded(self, res) -> None:
        if isinstance(res, Exception):
            self.count_lb.configure(text=f"扫描失败：{res}")
            return
        self.cands = res
        self._render()

    # ---------- 按文件夹扫（绿色版 / 便携软件） ----------
    def _pick_folder(self) -> None:
        if getattr(self, "_folder_busy", False):
            return
        path = filedialog.askdirectory(title="选择要扫描的文件夹，例如 E:\\")
        if not path:
            return
        self._folder_busy = True
        self.btn_folder.set_text("扫描中…")
        self.btn_folder.set_enabled(False)
        root = Path(path)
        apps = self.app.cfg.get("apps", [])
        known = {a.get("repo", "") for a in apps}
        names = {a.get("name", "") for a in apps}
        self.app.run_bg(lambda: scanner.scan_folder(root, known, names),
                        lambda res: self._folder_loaded(res, root))

    def _folder_loaded(self, res, root) -> None:
        self._folder_busy = False
        self.btn_folder.set_text("扫描文件夹…")
        self.btn_folder.set_enabled(True)
        if isinstance(res, Exception):
            self.count_lb.configure(text=f"扫描失败：{res}")
            return
        have = {c.location.lower() for c in self.cands}
        fresh = [c for c in res if (c.location or "").lower() not in have]
        self.cands.extend(fresh)
        # 有新东西就切到「全部」，否则用户看不到
        if fresh:
            self.mode = "all"
            self._set_mode_style()
        self._render()
        if not fresh:
            self.page.toast(f"{root} 下没找到新的可执行程序", "warn", )
        else:
            self.count_lb.configure(
                text=f"{root} 下找到 {len(fresh)} 个 · 共 {len(self.cands)} 个 · "
                     f"可添加 {len(self.checks)} 个")

    # ---------- 视图 ----------
    def set_mode(self, key: str) -> None:
        self.mode = key
        self._set_mode_style()
        self._render()

    def _set_mode_style(self) -> None:
        for k, lb in self.chip_widgets.items():
            active = k == self.mode
            lb.configure(bg=self.p["card_hover"] if active else self.p["bg"],
                         fg=self.p["text"] if active else self.p["text_muted"])

    def _render(self) -> None:
        for w in self.scroll.inner.winfo_children():
            w.destroy()
        self.checks.clear()
        shown = [c for c in self.cands if self.mode == "all" or c.repo]
        if not shown:
            tk.Label(self.scroll.inner, text="没有找到符合条件的软件",
                     bg=self.p["bg"], fg=self.p["text_muted"],
                     font=theme.font(9)).pack(pady=40)
            self._update_count()
            return

        for c in shown:
            bg = self.p["bg"]
            row = tk.Frame(self.scroll.inner, bg=bg)
            row.pack(fill="x", pady=1)
            usable = not c.already_added
            var = tk.BooleanVar(value=False)
            cb = CheckBox(row, var, self.p, bg, command=self._update_count,
                          disabled=not usable)
            cb.pack(side="left", padx=(2, 8), pady=4)
            if usable:
                self.checks[c.key] = (var, c)

            tk.Label(row, text=scanner.clean_name(c.name), bg=bg,
                     fg=self.p["text_muted"] if c.already_added else self.p["text"],
                     font=theme.font(9, usable), anchor="w").pack(side="left")

            if c.already_added:
                tag, color = "已在列表", self.p["text_muted"]
            elif c.repo:
                tag, color = c.repo, self.p["accent"]
            else:
                tag, color = "未识别仓库 · 可添加后手填", self.p["orange"]
            tk.Label(row, text=tag, bg=bg, fg=color, font=theme.font(8),
                     anchor="e").pack(side="right", padx=(8, 6))

        self._update_count()

    def _update_count(self) -> None:
        n = sum(1 for var, _c in self.checks.values() if var.get())
        no_repo = sum(1 for var, c in self.checks.values() if var.get() and not c.repo)
        total = len(self.cands)
        tail = f"（{no_repo} 个需手填仓库）" if no_repo else ""
        self.count_lb.configure(
            text=f"已选 {n} 个 · 共扫描到 {total} 个程序 · 可添加 {len(self.checks)} 个{tail}")

    # ---------- 动作 ----------
    def _add(self) -> None:
        picked = [c for var, c in self.checks.values() if var.get()]
        if not picked:
            self.page.toast("先勾选要加入的软件", "warn")
            return
        apps = self.app.cfg["apps"]
        existing_repos = {a.get("repo", "").lower() for a in apps if a.get("repo")}
        existing_names = {a.get("name", "").lower() for a in apps if not a.get("repo")}
        added = 0
        linked = 0
        no_repo = []
        for c in picked:
            name = scanner.clean_name(c.name)
            # 注册表条目用它的安装目录，绿色包用包根：两种情况都算"本机已装"
            pkg = (c.package_dir or c.location or "")
            if pkg and not Path(pkg).is_dir():
                pkg = ""
            if c.repo:
                if c.repo.lower() in existing_repos:
                    # 已在列表里但还没绑定本地目录：顺手记上，之后更新就更新这份
                    old = next((a for a in apps
                                if a.get("repo", "").lower() == c.repo.lower()), None)
                    if (old is not None and not (old.get("local_dir") or "").strip()
                            and pkg and Path(pkg).is_dir()):
                        old["local_dir"] = pkg
                        linked += 1
                    continue
                existing_repos.add(c.repo.lower())
            else:
                if name.lower() in existing_names:
                    continue
                existing_names.add(name.lower())
                no_repo.append(name)
            apps.append({
                "repo": c.repo or "",
                "name": name,
                "asset_pattern": "",
                "install_dir": "",
                "local_dir": pkg if c.repo else "",
                "source": "scan",
                "display_name": c.name if not c.repo else "",
                "detected_dir": (c.location or "") if not c.repo else "",
            })
            added += 1

        if added or linked:
            cfgmod.save_config(self.app.cfg)
            self.page.reload()
        self.destroy()

        if not added:
            self.page.toast("已关联本地目录" if linked else "这些软件已经在列表里了",
                            "ok")
            return

        if no_repo:
            preview = "、".join(no_repo[:3]) + ("…" if len(no_repo) > 3 else "")
            MessageModal(
                self.page, "需要手动填写仓库地址",
                f"系统未识别到 {len(no_repo)} 个软件的仓库地址，需要手动添加仓库地址方可管理。\n\n"
                f"{preview}\n\n"
                "它们已经加进列表了：点该条右侧的「添加仓库地址」，"
                "把 GitHub 地址栏里的 owner/repo 粘进去即可。")
            self.page.toast(f"已加入 {added} 个，其中 {len(no_repo)} 个待填仓库", "warn")
        else:
            self.page.toast(f"已加入 {added} 个软件，正在检查版本…", "ok")
            for a in apps[-added:]:
                self.page.recheck(a)
