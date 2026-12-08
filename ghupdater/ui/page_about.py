"""关于页：版本、数据目录、注册表备份还原、免责声明。"""
from __future__ import annotations

import subprocess
import tkinter as tk
import webbrowser

from .. import config as cfgmod
from .. import uninstaller
from . import theme
from .dialogs import MessageModal
from .widgets import RoundedButton, ScrollFrame

REPO_URL = "https://github.com/your-name/GitHubUpdater"


class AboutPage(tk.Frame):
    def __init__(self, master, app):
        super().__init__(master, bg=app.p["bg"])
        self.app = app
        self.p = app.p
        self._build()

    def _build(self) -> None:
        p = self.p
        header = tk.Frame(self, bg=p["bg"])
        header.pack(fill="x", padx=26, pady=(22, 8))
        tk.Label(header, text="关于", bg=p["bg"], fg=p["text"], font=theme.font(15, True)).pack(anchor="w")
        tk.Label(header, text="GitHub 软件管家 · 开源（MIT）", bg=p["bg"], fg=p["text_muted"],
                 font=theme.font(8)).pack(anchor="w", pady=(4, 0))

        wrap = ScrollFrame(self, p, bg=p["bg"])
        wrap.pack(fill="both", expand=True, padx=26, pady=(4, 10))
        body = wrap.inner
        body.grid_columnconfigure(0, weight=1)

        # 信息卡
        card = tk.Frame(body, bg=p["card"], highlightthickness=1, highlightbackground=p["border"])
        card.grid(row=0, column=0, sticky="ew", pady=(6, 16))
        info = [
            ("版本", f"v{cfgmod.APP_VERSION}"),
            ("数据目录", str(cfgmod.data_dir())),
            ("接口", "GitHub REST API v3"),
            ("日志", str(cfgmod.LOG_PATH)),
        ]
        for i, (k, v) in enumerate(info):
            row = tk.Frame(card, bg=p["card"])
            row.pack(fill="x", padx=16, pady=7)
            tk.Label(row, text=k, bg=p["card"], fg=p["text_muted"], font=theme.font(8),
                     width=10, anchor="w").pack(side="left")
            tk.Label(row, text=v, bg=p["card"], fg=p["text"], font=theme.font(8),
                     anchor="w").pack(side="left")

        # 注册表备份
        tk.Label(body, text="注册表备份", bg=p["bg"], fg=p["text"],
                 font=theme.font(10, True), anchor="w").grid(row=1, column=0, sticky="w", pady=(0, 2))
        tk.Label(body, text="每次卸载前自动导出，可在这里还原", bg=p["bg"], fg=p["text_dim"],
                 font=theme.font(7), anchor="w").grid(row=2, column=0, sticky="w", pady=(0, 8))

        self.backup_box = tk.Frame(body, bg=p["card"], highlightthickness=1,
                                   highlightbackground=p["border"])
        self.backup_box.grid(row=3, column=0, sticky="ew", pady=(0, 16))
        self.backup_list = tk.Frame(self.backup_box, bg=p["card"])
        self.backup_list.pack(fill="x", padx=4, pady=4)
        self._refresh_backups()

        # 底部操作
        actions = tk.Frame(body, bg=p["bg"])
        actions.grid(row=4, column=0, sticky="ew", pady=(0, 10))
        RoundedButton(actions, "打开数据目录", self._open_data, width=104, kind="ghost",
                      palette=p, parent_bg=p["bg"]).pack(side="left", padx=(0, 8))
        RoundedButton(actions, "打开项目主页", lambda: webbrowser.open(REPO_URL), width=110,
                      kind="ghost", palette=p, parent_bg=p["bg"]).pack(side="left", padx=(0, 8))
        RoundedButton(actions, "刷新备份列表", self._refresh_backups, width=104, kind="ghost",
                      palette=p, parent_bg=p["bg"]).pack(side="left")

        # 免责声明
        note = tk.Frame(body, bg=p["bg"])
        note.grid(row=5, column=0, sticky="ew", pady=(10, 24))
        tk.Label(note, text="免责声明", bg=p["bg"], fg=p["text_muted"],
                 font=theme.font(8, True), anchor="w").pack(anchor="w")
        tk.Label(note,
                 text="本工具通过 GitHub 公开接口获取 Release 信息并下载安装包，不内置任何代理节点，"
                      "不修改系统网络配置。使用者应遵守所在地法律法规与各软件的开源许可。"
                      "卸载功能会清理本工具能明确识别的文件与注册表项，不保证覆盖第三方组件。",
                 bg=p["bg"], fg=p["text_dim"], font=theme.font(7), justify="left",
                 anchor="w", wraplength=680).pack(anchor="w", pady=(4, 0))

    def _open_data(self) -> None:
        subprocess.Popen(["explorer", str(cfgmod.data_dir())])

    def _refresh_backups(self) -> None:
        for w in self.backup_list.winfo_children():
            w.destroy()
        files = uninstaller.list_reg_backups()
        p = self.p
        if not files:
            tk.Label(self.backup_list, text="暂无备份", bg=p["card"], fg=p["text_dim"],
                     font=theme.font(8), anchor="w").pack(fill="x", padx=12, pady=10)
            return
        for f in files[-12:][::-1]:
            row = tk.Frame(self.backup_list, bg=p["card"])
            row.pack(fill="x", padx=8, pady=2)
            tk.Label(row, text=f.parent.name, bg=p["card"], fg=p["text"], font=theme.font(8),
                     width=16, anchor="w").pack(side="left", padx=(8, 0))
            tk.Label(row, text=f.name, bg=p["card"], fg=p["text_muted"], font=theme.font(8),
                     anchor="w").pack(side="left", fill="x", expand=True)
            RoundedButton(row, "还原", lambda path=f: self._restore(path), width=52, height=24,
                          kind="ghost", palette=p, parent_bg=p["card"], font_size=8).pack(side="right", padx=6)

    def _restore(self, path) -> None:
        def do():
            ok, msg = uninstaller.restore_registry(path)
            MessageModal(self, "还原注册表", msg if ok else f"失败：{msg}",
                         danger=not ok)
        MessageModal(self, "确认还原", f"将导入以下注册表备份：\n{path.name}\n\n"
                                      "这会覆盖同名键的当前值，确定继续吗？",
                     buttons=[("取消", lambda: None, "ghost"), ("还原", do, "secondary")])