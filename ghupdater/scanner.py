"""扫描本机已安装的软件，尽量认出它们的 GitHub 仓库。

只读取注册表卸载项和已知安装目录，不启动任何程序、不联网。
识别依据：注册表里的项目主页/帮助链接、安装目录里的 .ghupdater.json。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import winreg
except ImportError:  # 非 Windows
    winreg = None  # type: ignore

GITHUB_RE = re.compile(r"github\.com[/\\:]([A-Za-z0-9_.\-]+)/([A-Za-z0-9_.\-]+)", re.I)

ROOTS = []
if winreg:
    ROOTS = [
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE,
         r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]

FIELDS = (
    "DisplayName", "DisplayVersion", "Publisher", "InstallLocation",
    "DisplayIcon", "URLInfoAbout", "URLUpdateInfo", "HelpLink",
    "UninstallString", "QuietUninstallString",
)

# 这些名字是系统组件或运行库，扫出来也没用
SKIP_WORDS = (
    "update for", "hotfix", "security update", "visual c++", ".net runtime",
    "windows sdk", "microsoft edge", "windows driver", "kb0",
    ".net host", "windows desktop runtime", "aspnet core", "directx",
    "visual basic/c++", "redistributable", "driver package",
    "nvidia", "realtek", "hid mini-driver", "intel(r)", "amd chipset",
    "windows software development kit", "python launcher",
)

# 形如「Python 3.13.17 Core Interpreter (64-bit)」这种分项，只留主条目
SUBCOMPONENT_RE = re.compile(r"^python\s+3\.\d+(?:\.\d+)?\s+[a-z]", re.I)


@dataclass
class Candidate:
    name: str
    version: str = ""
    publisher: str = ""
    location: str = ""
    repo: str = ""
    source: str = "注册表"
    installed_by_us: bool = False
    already_added: bool = False
    reason: str = ""
    package_dir: str = ""

    @property
    def key(self) -> str:
        return (self.repo or self.name).lower()


def _clean_repo(owner: str, name: str) -> str:
    name = re.sub(r"\.git$", "", name)
    name = re.split(r"[?#/]", name)[0]
    if not owner or not name:
        return ""
    if name.lower() in ("releases", "issues", "wiki", "tree", "blob", "raw"):
        return ""
    return f"{owner}/{name}"


def repo_from_text(text: str) -> str:
    """从一段文字里抠出 owner/repo，抠不到返回空串。"""
    if not text:
        return ""
    m = GITHUB_RE.search(text)
    if not m:
        return ""
    return _clean_repo(m.group(1), m.group(2))


def clean_name(name: str) -> str:
    """去掉「版本 1.2.3」「v1.2.3」这类后缀，只留软件名。"""
    n = re.sub(r"\s*(版本|version)\s*v?[\d.]+.*$", "", name, flags=re.I)
    n = re.sub(r"\s+v?\d+(\.\d+){1,3}.*$", "", n)
    return (n or name).strip()


def _reg_values(hive: Any, path: str) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        with winreg.OpenKey(hive, path) as k:
            for name in FIELDS:
                try:
                    val, _ = winreg.QueryValueEx(k, name)
                except OSError:
                    continue
                if isinstance(val, str) and val.strip():
                    out[name] = val.strip()
    except OSError:
        return {}
    return out


def _scan_managed(apps_root: Path) -> list[Candidate]:
    """本工具装过的软件：目录里有 .ghupdater.json，仓库是确定的。"""
    found: list[Candidate] = []
    if not apps_root.exists():
        return found
    for d in apps_root.iterdir():
        meta = d / ".ghupdater.json"
        if not meta.exists():
            continue
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        found.append(Candidate(
            name=d.name, version=data.get("tag", ""), location=str(d),
            source="本工具安装", installed_by_us=True,
            reason="安装目录里有本工具的记录",
        ))
    return found


def _guess_location(values: dict[str, str]) -> str:
    loc = values.get("InstallLocation", "").strip().strip('"')
    if loc and Path(loc).exists():
        return loc
    icon = values.get("DisplayIcon", "").strip().strip('"')
    if icon:
        icon = icon.split(",")[0].strip().strip('"')
        p = Path(icon)
        if p.exists():
            return str(p.parent if p.is_file() else p)
    return loc


def scan_local(apps_root: Path | None = None,
               known_repos: set[str] | None = None,
               known_names: set[str] | None = None) -> list[Candidate]:
    """返回扫描结果。已在列表里的条目会标记 already_added。"""
    known = {r.lower() for r in (known_repos or set())}
    known_n = {n.strip().lower() for n in (known_names or set()) if n}
    results: list[Candidate] = []
    seen: set[str] = set()

    for cand in _scan_managed(apps_root) if apps_root else []:
        results.append(cand)
        seen.add(cand.name.lower())

    for hive, root in ROOTS:
        try:
            with winreg.OpenKey(hive, root) as rk:
                count = winreg.QueryInfoKey(rk)[0]
                names = []
                for i in range(count):
                    try:
                        names.append(winreg.EnumKey(rk, i))
                    except OSError:
                        break
        except OSError:
            continue

        for sub in names:
            values = _reg_values(hive, f"{root}\\{sub}")
            name = values.get("DisplayName", "").strip()
            if not name or name.lower() in seen:
                continue
            low = name.lower()
            if any(w in low for w in SKIP_WORDS):
                continue
            if SUBCOMPONENT_RE.match(name):
                continue

            location = _guess_location(values)
            repo = ""
            reason = ""
            for field_name in ("URLInfoAbout", "URLUpdateInfo", "HelpLink",
                               "UninstallString", "DisplayIcon", "Publisher"):
                repo = repo_from_text(values.get(field_name, ""))
                if repo:
                    reason = f"注册表 {field_name} 里写着 GitHub 地址"
                    break

            seen.add(low)
            results.append(Candidate(
                name=name,
                version=values.get("DisplayVersion", ""),
                publisher=values.get("Publisher", ""),
                location=location,
                repo=repo,
                reason=reason or "未找到 GitHub 来源，需要手动指定仓库",
                already_added=(bool(repo) and repo.lower() in known)
                              or clean_name(name).lower() in known_n,
            ))

    results.sort(key=lambda c: (not bool(c.repo), c.name.lower()))
    return results


# ---------- 绿色版 / 便携软件：按文件夹扫 ----------
SKIP_DIR_NAMES = {
    ".git", ".svn", ".hg", ".idea", ".vscode", "node_modules", "__pycache__",
    "cache", "caches", "shader-cache", "shadercache", "logs", "log",
    "$recycle.bin", "system volume information", "windows", "winsxs",
    "recovery", "temp", "tmp", "dist", "build", "obj", ".cache", "crashpad",
    "locales", "resources", "plugins", "docs",
}

EXE_SKIP_RE = re.compile(
    r"(unins|uninst|update|updater|setup|install|crash|report|redist|dxsetup|"
    r"vc_?redist|helper|service|elevate|register)", re.I)

HINT_TEXT_EXT = {".txt", ".md", ".ini", ".cmd", ".bat", ".ps1", ".json"}
HINT_MAX_BYTES = 400_000

# GitHub 上这些不是用户仓库，别当仓库地址用
BAD_REPO_NAMES = {
    "features", "topics", "sponsors", "marketplace", "login", "settings",
    "pricing", "about", "apps", "explore", "collections", "trending", "new",
    "organizations", "site", "help", "security", "join", "search",
}


def _norm_name(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _name_matches(cand: str, repo_name: str) -> bool:
    """候选程序名和仓库名得沾点边，否则宁可留空让用户自己填。"""
    a, b = _norm_name(cand), _norm_name(repo_name)
    if len(a) < 3 or len(b) < 2:
        return False
    return a in b or b in a


def _repo_from_texts(dirs: list[Path], cand_name: str = "") -> str:
    """在自身和上级目录的说明文件里找 GitHub 地址（去掉明显不是仓库的）。"""
    for d in dirs:
        try:
            items = list(d.iterdir())
        except OSError:
            continue
        items.sort(key=lambda p: (0 if p.name.lower().startswith(("readme", "build")) else 1,
                                  p.name.lower()))
        for f in items:
            if not f.is_file() or f.suffix.lower() not in HINT_TEXT_EXT:
                continue
            try:
                if f.stat().st_size > HINT_MAX_BYTES:
                    continue
                raw = f.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for m in GITHUB_RE.finditer(raw):
                repo = _clean_repo(m.group(1), m.group(2))
                if not repo:
                    continue
                owner, name = repo.split("/", 1)
                if name.lower() in BAD_REPO_NAMES or owner.lower() in BAD_REPO_NAMES:
                    continue
                if cand_name and not _name_matches(cand_name, name):
                    continue
                return repo
    return ""


def _package_root(d: Path, root: Path) -> Path:
    """绿色包真正的根目录：exe 放在 bin/app/dist 里时，上一层才是该覆盖的地方。"""
    if d.name.lower() in {"bin", "app", "dist", "core", "x64", "x86"}:
        up = d.parent
        if up != root.parent and up.is_dir():
            try:
                # 上一层要像"包根"：有 README/说明/其它子目录，或者本来就在扫描根下
                names = [e.name.lower() for e in up.iterdir()]
            except OSError:
                names = []
            if any(n.startswith(("readme", "read me", "说明", "build", "license")) for n in names):
                return up
    return d


def scan_folder(root: Path, known_repos: set[str] | None = None,
                known_names: set[str] | None = None,
                depth: int = 2, max_dirs: int = 6000) -> list[Candidate]:
    """按文件夹找便携版软件：目录里有 exe 就算一个，再从 README/BUILD 里认仓库。"""
    root = Path(root)
    if not root.exists():
        return []
    known = {r.lower() for r in (known_repos or set())}
    known_n = {n.strip().lower() for n in (known_names or set()) if n}
    out: list[Candidate] = []
    seen_keys: set[str] = set()
    seen_dirs: set[str] = set()

    queue: list[tuple[Path, int]] = [(root, 0)]
    visited = 0
    while queue:
        d, lvl = queue.pop(0)
        real = str(d).lower()
        if real in seen_dirs:
            continue
        seen_dirs.add(real)
        visited += 1
        if visited > max_dirs:
            break
        try:
            entries = list(d.iterdir())
        except OSError:
            continue

        exes: list[tuple[int, Path]] = []
        subs: list[Path] = []
        for e in entries:
            try:
                if e.is_dir():
                    low = e.name.lower()
                    if (lvl < depth and low not in SKIP_DIR_NAMES
                            and not e.name.startswith((".", "$"))):
                        subs.append(e)
                elif e.suffix.lower() == ".exe" and not EXE_SKIP_RE.search(e.name):
                    exes.append((e.stat().st_size, e))
            except OSError:
                continue

        if exes:
            exes.sort(reverse=True)
            exe = exes[0][1]
            name = exe.stem
            key = name.lower()
            if key not in seen_keys:
                seen_keys.add(key)
                hint_dirs = [d]
                p = d
                # 往上最多再看两层，绿色包常把 README 放在上一层
                for _ in range(2):
                    if p.parent == p or p == root:
                        break
                    p = p.parent
                    hint_dirs.append(p)
                repo = _repo_from_texts(hint_dirs, name)
                out.append(Candidate(
                    name=name,
                    version="",
                    location=str(d),
                    repo=repo,
                    source=str(d),
                    reason=(f"目录里的说明文件提到 {repo}" if repo
                            else "便携软件，没找到 GitHub 来源"),
                    already_added=(bool(repo) and repo.lower() in known)
                                  or clean_name(name).lower() in known_n,
                    package_dir=str(_package_root(d, root)),
                ))
            continue  # 这个目录已经有程序了，不再往下钻

        for s in subs:
            queue.append((s, lvl + 1))

    out.sort(key=lambda c: (not bool(c.repo), c.name.lower()))
    return out