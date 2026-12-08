"""安装、更新与回滚。

版本策略：
- 便携版（zip / 7z）：解压到 <软件目录>/current，旧版本整目录移到 backups/<tag>，回滚直接换回来。
- 安装包（exe / msi）：保存到 <软件目录>/packages/<tag>/，由用户确认后运行安装程序；回滚时重新运行上一版安装包。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import config as cfgmod
from .github import asset_kind
from .net import download

CREATE_NO_WINDOW = 0x08000000


@dataclass
class InstallResult:
    ok: bool
    message: str
    path: Path | None = None
    need_run_installer: bool = False
    installer_path: Path | None = None
    warnings: list[str] = field(default_factory=list)


def app_paths(cfg: dict[str, Any], app: dict[str, Any]) -> dict[str, Path]:
    base = cfgmod.app_dir_for(cfg, app)
    local = str(app.get("local_dir") or "").strip()
    if not local:
        # 配置被覆盖时还有一层兜底：绑定关系也记在元数据里
        local = str(cfgmod.load_meta(base).get("local_dir") or "").strip()
    if local:
        # 就地管理：用户自己装在哪就更新在哪，备份放同盘隐藏目录（移动是瞬时的）
        cur = Path(local)
        return {
            "base": base,
            "current": cur,
            "backups": cur.parent / f".{cur.name}-backups",
            "packages": base / "packages",
            "downloads": base / "downloads",
        }
    return {
        "base": base,
        "current": base / "current",
        "backups": base / "backups",
        "packages": base / "packages",
        "downloads": base / "downloads",
    }


def installed_tag(cfg: dict[str, Any], app: dict[str, Any]) -> str:
    meta = cfgmod.load_meta(app_paths(cfg, app)["base"])
    return str(meta.get("tag") or "")


_VER_LINE_RE = re.compile(r"(?:version|build|ver)\s*[:=]?\s*v?(\d+\.\d+(?:\.\d+)?)", re.I)
_DIR_VER_RE = re.compile(r"v?(\d+\.\d+(?:\.\d+)?)")
_VER_FILES = ("version.txt", "VERSION", "version", "build.txt", "BUILD.txt",
              "readme.txt", "README.txt", "README.md", "README")


def detect_local_version(folder: Path) -> str:
    """扫进来的绿色包没记过版本号：从目录名和说明文件里认一下。"""
    if not folder.is_dir():
        return ""
    m = _DIR_VER_RE.search(folder.name)
    if m:
        return "v" + m.group(1)
    for name in _VER_FILES:
        p = folder / name
        if not p.is_file():
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")[:4096]
        except OSError:
            continue
        m = _VER_LINE_RE.search(text)
        if m:
            return "v" + m.group(1)
    return ""


def current_state(cfg: dict[str, Any], app: dict[str, Any]) -> tuple[str, bool]:
    """返回 (当前版本, 本地是否确实有一份)。

    规则：扫描进来的（有 local_dir）一律按已安装处理；但每次检查都要先看
    那个文件夹还在不在，被删掉了就当作没装，按未安装的流程走。
    版本号优先用安装记录，没有记录就从目录名/说明文件里认，认不出返回空串。
    """
    tag = installed_tag(cfg, app)
    cur = app_paths(cfg, app)["current"]
    try:
        alive = cur.is_dir() and any(cur.iterdir())
    except OSError:
        alive = False
    if not alive:
        # 老条目没存 local_dir，退回去用扫描时记的安装目录看还在不在
        det = str(app.get("detected_dir") or "").strip()
        if det:
            try:
                if Path(det).is_dir() and any(Path(det).iterdir()):
                    cur = Path(det)
                    alive = True
            except OSError:
                alive = False
    if not alive:
        return "", False
    if tag:
        return tag, True
    return detect_local_version(cur), True


def is_scanned(app: dict[str, Any]) -> bool:
    """扫描导入的条目会带 local_dir（用户自己的安装位置）。"""
    return bool((app.get("local_dir") or "").strip()) or app.get("source") == "scan"


def list_backups(cfg: dict[str, Any], app: dict[str, Any]) -> list[dict[str, Any]]:
    """返回可用备份，按时间倒序：[{tag, path, kind, size, time}]"""
    p = app_paths(cfg, app)
    out: list[dict[str, Any]] = []
    if p["backups"].exists():
        for d in p["backups"].iterdir():
            if not d.is_dir() or d.name.startswith("."):
                continue
            m = re.match(r"^(.*)__(\d{8}-\d{6})$", d.name)
            tag = m.group(1) if m else d.name
            out.append({
                "tag": tag, "path": d, "kind": "portable",
                "size": dir_size(d), "time": d.stat().st_mtime,
            })
    if p["packages"].exists():
        for d in p["packages"].iterdir():
            if not d.is_dir() or d.name.startswith("."):
                continue
            files = [f for f in d.iterdir() if f.is_file()]
            if files:
                out.append({
                    "tag": d.name, "path": files[0], "kind": "installer",
                    "size": files[0].stat().st_size, "time": d.stat().st_mtime,
                })
    out.sort(key=lambda x: x["time"], reverse=True)
    return out


def dir_size(p: Path) -> int:
    total = 0
    try:
        for root, _dirs, files in os.walk(p):
            for f in files:
                try:
                    total += (Path(root) / f).stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def install_release(
    cfg: dict[str, Any],
    app: dict[str, Any],
    release: dict[str, Any],
    asset: dict[str, Any],
    progress: Callable[[int, int], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> InstallResult:
    """下载并安装指定 release。"""
    tag = str(release.get("tag_name") or "").strip()
    asset_name = asset.get("name", "")
    url = asset.get("browser_download_url", "")
    if not url:
        return InstallResult(False, "该版本没有可下载的安装包")
    if not tag:
        return InstallResult(False, "版本号缺失")

    p = app_paths(cfg, app)
    p["downloads"].mkdir(parents=True, exist_ok=True)
    dest = p["downloads"] / asset_name
    meta = cfgmod.load_meta(p["base"])
    old_tag = str(meta.get("tag") or "")
    local = str(app.get("local_dir") or "").strip()
    if local:
        meta["local_dir"] = local
    kind = asset_kind(asset_name)

    try:
        download(url, dest, on_progress=progress, cancelled=cancelled,
                 mirror=cfg.get("mirror", ""), proxy=cfg.get("proxy", ""))
    except Exception as e:
        return InstallResult(False, f"下载失败：{e}")

    warnings: list[str] = []
    if kind in ("portable", "archive"):
        ok, msg = _install_portable(p, dest, tag, old_tag, cfg)
        if not ok:
            return InstallResult(False, msg)
        _record(meta, tag, asset_name, "portable", kind)
        cfgmod.save_meta(p["base"], meta)
        _maybe_prune(cfg, app)
        return InstallResult(True, f"已安装 {tag}", path=p["current"], warnings=warnings)

    if kind == "installer":
        pkg_dir = p["packages"] / cfgmod.safe_name(tag)
        pkg_dir.mkdir(parents=True, exist_ok=True)
        target = pkg_dir / asset_name
        if target.exists():
            target.unlink()
        shutil.move(str(dest), str(target))
        _record(meta, tag, asset_name, "installer", kind)
        cfgmod.save_meta(p["base"], meta)
        return InstallResult(
            True, f"安装包已下载（{tag}）", path=target,
            need_run_installer=True, installer_path=target,
            warnings=["这是安装包版本，需要运行安装程序完成安装；回滚时会重新运行上一版安装包"],
        )

    return InstallResult(False, f"不支持的安装包类型：{asset_name}")


def _install_portable(p: dict[str, Path], archive: Path, tag: str, old_tag: str, cfg: dict[str, Any]) -> tuple[bool, str]:
    """解压 zip 并切换 current 目录，旧版本进 backups。"""
    if archive.suffix.lower() != ".zip":
        return False, f"{archive.name} 是压缩包但本工具仅支持 zip 自动解压，请手动解压"
    # 解压目录放在目标同盘，最后一步 move 才是瞬时的（跨盘要整份复制）
    tmp = p["current"].parent / f".{p['current'].name}-staging_{int(time.time())}"
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(archive) as zf:
            for member in zf.infolist():
                name = member.filename
                # 简单防目录穿越
                if ".." in name or name.startswith(("/", "\\")):
                    return False, "压缩包内容异常，已中止"
            zf.extractall(tmp)
    except Exception as e:
        shutil.rmtree(tmp, ignore_errors=True)
        return False, f"解压失败：{e}"

    # zip 里只有一个文件夹时，把它作为程序根目录（先摊平再移回，避免多出中间目录）
    entries = [e for e in tmp.iterdir() if not e.name.startswith("__MACOSX")]
    if len(entries) == 1 and entries[0].is_dir():
        inner = entries[0]
        flat = tmp / "_flat_tmp"
        flat.mkdir()
        for e in list(inner.iterdir()):
            shutil.move(str(e), str(flat / e.name))
        inner.rmdir()
        for e in list(flat.iterdir()):
            shutil.move(str(e), str(tmp / e.name))
        flat.rmdir()

    current = p["current"]
    if current.exists():
        if cfg.get("auto_backup", True):
            p["backups"].mkdir(parents=True, exist_ok=True)
            safe = cfgmod.safe_name(old_tag) if old_tag else "未记录版本"
            target = p["backups"] / safe
            if target.exists():
                target = p["backups"] / f"{safe}__{time.strftime('%Y%m%d-%H%M%S')}"
            try:
                shutil.move(str(current), str(target))
            except OSError as e:
                shutil.rmtree(tmp, ignore_errors=True)
                return False, f"旧版本备份失败（可能程序正在运行）：{e}"
        else:
            try:
                shutil.rmtree(current)
            except OSError as e:
                shutil.rmtree(tmp, ignore_errors=True)
                return False, f"无法替换旧文件（可能程序正在运行）：{e}"
    try:
        shutil.move(str(tmp), str(current))
    except OSError as e:
        shutil.rmtree(tmp, ignore_errors=True)
        return False, f"写入安装目录失败：{e}"
    return True, "ok"


def _record(meta: dict[str, Any], tag: str, asset: str, kind: str, asset_type: str) -> None:
    meta["tag"] = tag
    meta["asset"] = asset
    meta["kind"] = kind
    meta["asset_type"] = asset_type
    meta["installed_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    hist = meta.get("history") or []
    hist.append({"tag": tag, "asset": asset, "kind": kind, "time": meta["installed_at"]})
    meta["history"] = hist[-50:]


def rollback(cfg: dict[str, Any], app: dict[str, Any], tag: str) -> InstallResult:
    """回滚到指定备份版本。"""
    backups = list_backups(cfg, app)
    target = next((b for b in backups if b["tag"] == tag), None)
    if target is None:
        return InstallResult(False, "找不到该版本的备份")

    p = app_paths(cfg, app)
    meta = cfgmod.load_meta(p["base"])
    cur_tag = str(meta.get("tag") or "")

    if target["kind"] == "installer":
        if not target["path"].exists():
            return InstallResult(False, "备份的安装包已丢失")
        _record(meta, tag, target["path"].name, "installer", "installer")
        cfgmod.save_meta(p["base"], meta)
        return InstallResult(True, f"已切换到 {tag} 的安装包", path=target["path"],
                            need_run_installer=True, installer_path=target["path"],
                            warnings=["需要运行上一版的安装程序完成降级"])

    current = p["current"]
    if not target["path"].exists():
        return InstallResult(False, "备份目录不存在")
    # 当前版本先留档，之后还能切回来；meta 里没有版本号时也要留，否则会把新文件写进旧目录里
    if current.exists():
        p["backups"].mkdir(parents=True, exist_ok=True)
        safe = cfgmod.safe_name(cur_tag) if cur_tag else "当前版本"
        keep = p["backups"] / f"{safe}__{time.strftime('%Y%m%d-%H%M%S')}"
        try:
            shutil.move(str(current), str(keep))
        except OSError as e:
            return InstallResult(False, f"备份当前版本失败（可能程序正在运行）：{e}")

    staging = p["backups"] / f".rollback_{int(time.time())}"
    try:
        p["backups"].mkdir(parents=True, exist_ok=True)
        shutil.move(str(target["path"]), str(staging))
    except OSError as e:
        return InstallResult(False, f"读取备份失败：{e}")
    try:
        shutil.move(str(staging), str(current))
    except OSError as e:
        shutil.move(str(staging), str(target["path"]))
        return InstallResult(False, f"还原失败：{e}")

    meta["tag"] = tag
    meta["kind"] = "portable"
    meta["installed_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    meta.setdefault("history", []).append(
        {"tag": tag, "asset": "-", "kind": "rollback", "time": meta["installed_at"]}
    )
    cfgmod.save_meta(p["base"], meta)
    return InstallResult(True, f"已回滚到 {tag}", path=current)


def backup_current(cfg: dict[str, Any], app: dict[str, Any]) -> InstallResult:
    """把现在这份完整复制成一份备份（复制，不动正在用的文件）。"""
    p = app_paths(cfg, app)
    cur = p["current"]
    if not cur.exists():
        return InstallResult(False, "还没装，没有可备份的文件")
    tag = installed_tag(cfg, app) or "手动备份"
    p["backups"].mkdir(parents=True, exist_ok=True)
    target = p["backups"] / f"{cfgmod.safe_name(tag)}__{time.strftime('%Y%m%d-%H%M%S')}"
    try:
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(cur, target)
    except OSError as e:
        return InstallResult(False, f"备份失败：{e}")
    return InstallResult(True, f"已备份当前版本（{tag}）", path=target)


def _maybe_prune(cfg: dict[str, Any], app: dict[str, Any]) -> None:
    keep = int(cfg.get("keep_backups") or 3)
    if keep <= 0:
        return
    dirs = [b for b in list_backups(cfg, app) if b["kind"] == "portable"]
    for b in dirs[keep:]:
        shutil.rmtree(b["path"], ignore_errors=True)


def run_installer(path: Path) -> tuple[bool, str]:
    """启动安装程序（不静默，交给用户点下一步）。"""
    try:
        if path.suffix.lower() == ".msi":
            subprocess.Popen(["msiexec", "/i", str(path)], close_fds=True)
        else:
            subprocess.Popen([str(path)], close_fds=True, cwd=str(path.parent))
        return True, "已启动安装程序"
    except OSError as e:
        return False, f"启动安装程序失败：{e}"


def open_folder(path: Path) -> None:
    if path.exists():
        subprocess.Popen(["explorer", str(path)])
    else:
        subprocess.Popen(["explorer", str(path.parent)])