"""配置与本地数据管理：只保存清单和偏好，安装状态存在各软件目录的 meta.json 里。"""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

APP_ID = "GitHubUpdater"
APP_TITLE = "GitHub 软件管家"
APP_VERSION = "0.1.0"


def data_dir() -> Path:
    """用户配置目录：%APPDATA%\\GitHubUpdater"""
    base = os.environ.get("APPDATA") or str(Path.home())
    d = Path(base) / APP_ID
    d.mkdir(parents=True, exist_ok=True)
    return d


CONFIG_PATH = data_dir() / "config.json"
BACKUP_DIR = data_dir() / "backups"
LOG_PATH = data_dir() / "uninstall_log.json"

DEFAULT_CONFIG: dict[str, Any] = {
    "theme": "dark",
    "install_root": str(Path.home() / "Apps"),
    "keep_backups": 3,
    "auto_backup": True,
    "mirror": "https://gh-proxy.com/",
    "proxy": "",
    "token": "",
    "include_prerelease": False,
    "auto_check_on_start": True,
    # 特别关注：后台按间隔自动查这些仓库
    "watched": [],
    "watch_interval_hours": 3,
    # 关闭窗口时的行为：ask=每次询问，minimize=最小化，exit=退出
    "close_action": "ask",
    "hosts_optimize": False,
    "apps": [],
    "window": {"w": 1400, "h": 900},
}

# 镜像站：拼在原始下载地址前面，例如 https://gh-proxy.com/https://github.com/...
MIRRORS = [
    ("直连 GitHub", ""),
    ("gh-proxy 镜像", "https://gh-proxy.com/"),
    ("ghfast 镜像", "https://ghfast.top/"),
    ("hk 镜像", "https://gh-proxy.net/"),
]


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def load_config() -> dict[str, Any]:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))  # 深拷贝默认值
    bak = CONFIG_PATH.with_suffix(".json.bak")
    for p in (CONFIG_PATH, bak):
        if not p.exists():
            continue
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(raw, dict):
            continue
        for k, v in raw.items():
            if k in cfg and isinstance(v, type(cfg[k])):
                cfg[k] = v
            elif k == "apps" and isinstance(v, list):
                cfg["apps"] = v
        break
    if not cfg.get("install_root"):
        cfg["install_root"] = str(Path.home() / "Apps")
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    """写配置前把上一版留成 config.json.bak，写坏了还能捞回来。"""
    if CONFIG_PATH.exists():
        try:
            bak = CONFIG_PATH.with_suffix(".json.bak")
            bak.write_bytes(CONFIG_PATH.read_bytes())
        except OSError:
            pass
    _atomic_write(CONFIG_PATH, json.dumps(cfg, ensure_ascii=False, indent=2))


SAFE_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_name(name: str) -> str:
    """把软件名变成合法的目录名。"""
    s = SAFE_RE.sub("_", name).strip().strip(".")
    return s or "app"


def app_dir_for(cfg: dict[str, Any], app: dict[str, Any]) -> Path:
    """软件安装目录：用户自定义优先，否则 install_root/软件名"""
    custom = (app.get("install_dir") or "").strip()
    if custom:
        return Path(custom)
    return Path(cfg["install_root"]) / safe_name(app.get("name") or app["repo"].split("/")[-1])


def meta_path(app_dir: Path) -> Path:
    return app_dir / ".ghupdater.json"


def load_meta(app_dir: Path) -> dict[str, Any]:
    p = meta_path(app_dir)
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return {}


def save_meta(app_dir: Path, meta: dict[str, Any]) -> None:
    app_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write(meta_path(app_dir), json.dumps(meta, ensure_ascii=False, indent=2))