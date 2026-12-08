"""卸载：调用官方卸载程序 → 清理安装目录 → 清理注册表 → 清理快捷方式。

原则：
- 只处理能明确对应到这个软件的注册表键，不做模糊全盘删除。
- 动手前把相关注册表分支导出成 .reg 备份，可在「关于 → 备份」里还原。
- 删除目录前做路径安全检查，拒绝盘根、系统目录、用户主目录这类危险路径。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import config as cfgmod
from .installer import app_paths

try:
    import winreg
except ImportError:  # 非 Windows 平台直接禁用
    winreg = None  # type: ignore

CREATE_NO_WINDOW = 0x08000000

UNINSTALL_ROOTS = [
    (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall") if winreg else None,
    (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall") if winreg else None,
    (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall") if winreg else None,
]
UNINSTALL_ROOTS = [r for r in UNINSTALL_ROOTS if r]

# 注册表根键的句柄数值 → reg.exe 认识的名称
# PyHKEY 的句柄形如 0xFFFFFFFF8000000x，取低 32 位即可归一
HIVE_NAMES = {
    0x80000000: "HKEY_CLASSES_ROOT",
    0x80000001: "HKEY_CURRENT_USER",
    0x80000002: "HKEY_LOCAL_MACHINE",
    0x80000003: "HKEY_USERS",
    0x80000005: "HKEY_CURRENT_CONFIG",
}


def _hive_to_name(hive: Any) -> str:
    """把 winreg 的根键对象/句柄转成 HKEY_xxx 字符串，供 reg.exe 使用。"""
    if isinstance(hive, str):
        short = {"HKCU": "HKEY_CURRENT_USER", "HKLM": "HKEY_LOCAL_MACHINE",
                 "HKCR": "HKEY_CLASSES_ROOT", "HKU": "HKEY_USERS",
                 "HKCC": "HKEY_CURRENT_CONFIG"}
        return short.get(hive.upper(), hive)
    for value in (getattr(hive, "handle", None), hive):
        try:
            code = int(value) & 0xFFFFFFFF
        except (TypeError, ValueError):
            continue
        name = HIVE_NAMES.get(code)
        if name:
            return name
    return str(hive)

# 允许清理的用户级缓存目录（只在名字能对上时才删）
CACHE_ROOTS = [
    Path(os.environ.get("APPDATA", "")),
    Path(os.environ.get("LOCALAPPDATA", "")),
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Temp",
]


@dataclass
class UninstallEntry:
    hive: Any
    key_path: str
    display_name: str
    display_version: str = ""
    publisher: str = ""
    install_location: str = ""
    uninstall_string: str = ""
    quiet_uninstall_string: str = ""

    @property
    def hive_name(self) -> str:
        return _hive_to_name(self.hive)

    @property
    def full_key(self) -> str:
        return f"{self.hive_name}\\{self.key_path}"


@dataclass
class UninstallPlan:
    app_name: str
    app_dir: Path
    entries: list[UninstallEntry] = field(default_factory=list)
    dirs: list[Path] = field(default_factory=list)
    shortcuts: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def reg_count(self) -> int:
        return len(self.entries)

    def summary(self) -> list[tuple[str, str]]:
        """给界面展示的清单：[(项目, 详情)]"""
        rows: list[tuple[str, str]] = []
        rows.append(("安装目录", str(self.app_dir)))
        if self.dirs:
            extra = [str(d) for d in self.dirs if d != self.app_dir]
            if extra:
                rows.append(("缓存与配置", "、".join(extra)))
        rows.append(("注册表项", f"{len(self.entries)} 项" + (
            "（" + "、".join(e.display_name or e.key_path.split("\\")[-1] for e in self.entries[:4]) + "）"
            if self.entries else "")))
        rows.append(("快捷方式", f"{len(self.shortcuts)} 个" if self.shortcuts else "无"))
        return rows


def _read_key(hive: Any, path: str) -> dict[str, str] | None:
    try:
        with winreg.OpenKey(hive, path) as k:
            out = {}
            for name in ("DisplayName", "DisplayVersion", "Publisher", "InstallLocation",
                         "UninstallString", "QuietUninstallString"):
                try:
                    val, _ = winreg.QueryValueEx(k, name)
                    out[name] = str(val)
                except OSError:
                    pass
            return out
    except OSError:
        return None


def scan_uninstall_entries(app_name: str, app_dir: Path,
                           alias: str = "") -> list[UninstallEntry]:
    """按显示名、安装位置匹配卸载项。保守匹配：名字完全相同/包含，或安装位置与本地目录重叠。

    alias 是扫描本地时拿到的原始显示名（如"云析 版本 1.3.1"），命中更准。
    """
    if not winreg:
        return []
    want = app_name.lower().strip()
    alias_low = (alias or "").lower().strip()
    targets = {str(app_dir).lower(), str(app_dir / "current").lower()}
    out: list[UninstallEntry] = []
    for hive, root in UNINSTALL_ROOTS:
        try:
            with winreg.OpenKey(hive, root) as rk:
                count = winreg.QueryInfoKey(rk)[0]
                for i in range(count):
                    try:
                        sub = winreg.EnumKey(rk, i)
                    except OSError:
                        continue
                    data = _read_key(hive, f"{root}\\{sub}")
                    if not data:
                        continue
                    dname = (data.get("DisplayName") or "").strip()
                    loc = (data.get("InstallLocation") or "").strip().strip('"').lower()
                    if not dname:
                        continue
                    hit = False
                    if dname.lower() == want:
                        hit = True
                    elif alias_low and dname.lower() == alias_low:
                        hit = True
                    elif want and want in dname.lower() and len(want) >= 4:
                        hit = True
                    elif loc and any(loc.rstrip("\\") == t.rstrip("\\") or
                                     loc.rstrip("\\").startswith(str(app_dir).lower()) for t in targets):
                        hit = True
                    if hit:
                        out.append(UninstallEntry(
                            hive=hive, key_path=f"{root}\\{sub}", display_name=dname,
                            display_version=data.get("DisplayVersion", ""),
                            publisher=data.get("Publisher", ""),
                            install_location=data.get("InstallLocation", ""),
                            uninstall_string=data.get("UninstallString", ""),
                            quiet_uninstall_string=data.get("QuietUninstallString", ""),
                        ))
        except OSError:
            continue
    return out


def find_shortcuts(app_name: str) -> list[Path]:
    roots = [
        Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
        Path(os.environ.get("PROGRAMDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
        Path(os.environ.get("USERPROFILE", "")) / "Desktop",
        Path(os.environ.get("PUBLIC", "")) / "Desktop",
    ]
    want = app_name.lower()
    hits: list[Path] = []
    for root in roots:
        if not root.exists():
            continue
        try:
            for p in root.rglob("*.lnk"):
                stem = p.stem.lower()
                if stem == want or (len(want) >= 4 and want in stem):
                    hits.append(p)
        except OSError:
            continue
    return hits


def find_cache_dirs(cfg: dict[str, Any], app: dict[str, Any]) -> list[Path]:
    """找用户级缓存/配置目录，只认名字基本一致的。"""
    name = (app.get("name") or "").strip()
    repo = app.get("repo", "").split("/")[-1]
    keys = {name.lower(), repo.lower()}
    keys.discard("")
    out: list[Path] = []
    for root in CACHE_ROOTS:
        if not root or not root.exists():
            continue
        try:
            for child in root.iterdir():
                if child.is_dir() and child.name.lower() in keys:
                    out.append(child)
        except OSError:
            continue
    return out


def build_plan(cfg: dict[str, Any], app: dict[str, Any]) -> UninstallPlan:
    p = app_paths(cfg, app)
    base = p["base"]
    # 扫描进来的软件：真实安装目录在注册表里，install_root 下推出来的那个不存在
    det = (app.get("detected_dir") or "").strip()
    if det and Path(det).exists() and not base.exists():
        base = Path(det)
    plan = UninstallPlan(app_name=app.get("name") or app.get("repo") or "未知软件", app_dir=base)
    plan.entries = scan_uninstall_entries(plan.app_name, base, app.get("display_name") or "")
    # 注册表里写了真实安装位置时以它为准（扫描进来的软件、手动装到别处的软件）
    if not base.exists() and plan.entries:
        loc = (plan.entries[0].install_location or "").strip().strip('"')
        if loc and Path(loc).exists():
            base = Path(loc)
            plan.app_dir = base
    plan.shortcuts = find_shortcuts(plan.app_name)
    plan.dirs = [d for d in find_cache_dirs(cfg, app)]
    if not plan.entries:
        plan.warnings.append("未找到系统卸载登记项，将只清理本地文件和快捷方式")
    return plan


def backup_registry(entries: list[UninstallEntry]) -> tuple[list[Path], str]:
    """导出注册表分支到 .reg。返回 (备份文件列表, 失败原因)。"""
    out: list[Path] = []
    reason = ""
    if not entries:
        return out, reason
    try:
        dest_dir = cfgmod.BACKUP_DIR / time.strftime("%Y%m%d-%H%M%S")
        dest_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return out, f"无法创建备份目录：{e}"
    for i, e in enumerate(entries):
        safe = cfgmod.safe_name(e.display_name or e.key_path.split("\\")[-1])
        f = dest_dir / f"{i:02d}_{safe}.reg"
        try:
            r = subprocess.run(["reg", "export", e.full_key, str(f), "/y"],
                               capture_output=True, timeout=30, creationflags=CREATE_NO_WINDOW)
            if f.exists() and f.stat().st_size > 0:
                out.append(f)
                continue
            msg = (r.stderr or r.stdout or b"").decode("mbcs", errors="ignore").strip()
            reason = f"{e.full_key} 导出失败" + (f"：{msg.splitlines()[0]}" if msg else "")
        except (OSError, subprocess.SubprocessError) as e2:
            reason = f"{e.full_key} 导出异常：{e2}"
            continue
    return out, reason


def _safe_to_delete(path: Path) -> tuple[bool, str]:
    try:
        rp = path.resolve()
    except OSError:
        return False, "路径无法解析"
    if not rp.exists():
        return False, "路径不存在"
    s = str(rp).lower()
    forbidden = {
        str(Path.home()).lower(),
        os.environ.get("WINDIR", "c:\\windows").lower(),
        os.environ.get("SYSTEMDRIVE", "c:").lower() + "\\",
        os.environ.get("PROGRAMFILES", "").lower(),
        os.environ.get("PROGRAMFILES(X86)", "").lower(),
        os.environ.get("APPDATA", "").lower(),
        os.environ.get("LOCALAPPDATA", "").lower(),
    }
    if s in {f.rstrip("\\") for f in forbidden if f}:
        return False, "目标是系统或用户根目录，已拒绝删除"
    # 至少要有一级父目录，避免删盘根
    if len(rp.parts) <= 2:
        return False, "目录层级过浅，已拒绝删除"
    return True, ""


def run_uninstaller(entry: UninstallEntry, timeout: int = 300) -> tuple[bool, str]:
    """优先静默卸载，否则调用官方卸载程序等用户操作完。"""
    cmd = entry.quiet_uninstall_string or entry.uninstall_string
    if not cmd:
        return False, "没有卸载命令"
    quiet = bool(entry.quiet_uninstall_string)
    try:
        proc = subprocess.Popen(cmd, shell=True, close_fds=True)
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return False, "卸载程序超时未结束"
        return True, ("已静默卸载" if quiet else "已运行官方卸载程序")
    except OSError as e:
        return False, f"调用卸载程序失败：{e}"


def _delete_reg_key(hive: Any, path: str) -> bool:
    if not winreg:
        return False
    try:
        key = winreg.OpenKey(hive, path, 0, winreg.KEY_ALL_ACCESS)
    except OSError:
        return False
    try:
        while True:
            try:
                sub = winreg.EnumKey(key, 0)
            except OSError:
                break
            _delete_reg_key(hive, f"{path}\\{sub}")
        winreg.CloseKey(key)
        winreg.DeleteKey(hive, path)
        return True
    except OSError:
        try:
            winreg.CloseKey(key)
        except OSError:
            pass
        return False


def execute_plan(
    plan: UninstallPlan,
    run_official: bool = True,
    cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """按计划执行卸载，返回结果明细。"""
    say = cb or (lambda _m: None)
    result: dict[str, Any] = {
        "ok": True, "steps": [], "reg_backup": [], "errors": [],
        "time": time.strftime("%Y-%m-%d %H:%M:%S"), "app": plan.app_name,
    }

    # 1. 注册表备份（先备份，后面删才有后悔药）
    backup, backup_err = backup_registry(plan.entries)
    result["reg_backup"] = [str(p) for p in backup]
    if plan.entries and not backup:
        result["errors"].append(
            "注册表备份失败，已中止卸载以确保安全"
            + (f"（{backup_err}）" if backup_err else ""))
        result["ok"] = False
        return result
    say(f"已备份 {len(backup)} 项注册表")

    # 2. 官方卸载程序
    if run_official and plan.entries:
        for e in plan.entries:
            if not (e.uninstall_string or e.quiet_uninstall_string):
                continue
            say(f"正在运行卸载程序：{e.display_name}")
            ok, msg = run_uninstaller(e)
            result["steps"].append(("运行官方卸载程序", "成功" if ok else "失败", msg))
            if not ok:
                result["errors"].append(f"{e.display_name}：{msg}")

    # 3. 删目录
    for d in [plan.app_dir] + [x for x in plan.dirs if x != plan.app_dir]:
        safe, why = _safe_to_delete(d)
        if not safe:
            if d.exists():
                result["steps"].append(("删除目录", "跳过", f"{d}：{why}"))
            continue
        say(f"正在删除 {d}")
        try:
            shutil.rmtree(d)
            result["steps"].append(("删除目录", "成功", str(d)))
        except OSError as e:
            result["steps"].append(("删除目录", "失败", f"{d}：{e}"))
            result["errors"].append(f"删除 {d} 失败：{e}")

    # 4. 删注册表项
    for e in plan.entries:
        if _delete_reg_key(e.hive, e.key_path):
            result["steps"].append(("清理注册表", "成功", e.full_key))
        else:
            result["steps"].append(("清理注册表", "失败或已移除", e.full_key))

    # 5. 删快捷方式
    for s in plan.shortcuts:
        try:
            s.unlink()
            result["steps"].append(("删除快捷方式", "成功", str(s)))
        except OSError as e:
            result["steps"].append(("删除快捷方式", "失败", f"{s}：{e}"))

    if result["errors"]:
        result["ok"] = False
    _log(result)
    return result


def _log(result: dict[str, Any]) -> None:
    try:
        logs = []
        if cfgmod.LOG_PATH.exists():
            logs = json.loads(cfgmod.LOG_PATH.read_text(encoding="utf-8"))
            if not isinstance(logs, list):
                logs = []
        logs.append(result)
        cfgmod.LOG_PATH.write_text(json.dumps(logs[-100:], ensure_ascii=False, indent=2), encoding="utf-8")
    except (OSError, json.JSONDecodeError):
        pass


def restore_registry(reg_file: Path) -> tuple[bool, str]:
    """还原注册表备份。"""
    try:
        r = subprocess.run(["reg", "import", str(reg_file)], capture_output=True,
                           timeout=60, creationflags=CREATE_NO_WINDOW)
        if r.returncode == 0:
            return True, "已还原"
        return False, r.stderr.decode("mbcs", errors="ignore") or "导入失败"
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)


def list_reg_backups() -> list[Path]:
    if not cfgmod.BACKUP_DIR.exists():
        return []
    out: list[Path] = []
    for d in sorted(cfgmod.BACKUP_DIR.iterdir(), reverse=True):
        if d.is_dir():
            out.extend(sorted(d.glob("*.reg")))
    return out