"""GitHub Release 查询与安装包筛选。"""
from __future__ import annotations

import re
from typing import Any

from .net import NetError, api_get

REPO_RE = re.compile(r"(?:github\.com[/:])?([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$")

# 判断 Windows 可用的分数
WIN_HINTS = ("win", "windows", "win64", "win32", "x64", "x86_64", "amd64", "setup", "installer", "portable")
BAD_HINTS = ("darwin", "macos", "osx", "linux", "ubuntu", "debian", "arm64", "aarch64", "android", "ios",
             "sha256", "checksums", ".sig", ".asc", ".txt", ".json", ".yml", ".yaml", "source", "src",
             ".tar", ".gz", ".deb", ".rpm", ".apk", ".dmg", ".pkg",
             "symbol", ".pdb", "debug", "dbg", "symbols")


def parse_repo(text: str) -> str:
    """接受 owner/repo、https://github.com/owner/repo、git@github.com:owner/repo.git 等写法。"""
    s = (text or "").strip().strip('"').strip("'")
    if not s:
        raise ValueError("仓库格式不对，应形如 owner/repo 或 GitHub 链接")

    if "://" in s:
        m = re.match(r"https?://([^/]+)/(.+)", s, re.I)
        if not m:
            raise ValueError("链接格式不对，请填 owner/repo 或 GitHub 仓库链接")
        host, rest = m.group(1).lower(), m.group(2)
        if host not in ("github.com", "www.github.com"):
            raise ValueError("只支持 GitHub 仓库（github.com）")
        s = rest
    elif "@github.com:" in s.lower():
        s = s.split("@", 1)[1].split(":", 1)[1]
    elif s.lower().startswith(("github.com/", "www.github.com/")):
        s = s.split("/", 1)[1]

    parts = [p for p in re.split(r"[/?#]", s) if p]
    if len(parts) < 2:
        raise ValueError("仓库格式不对，应形如 owner/repo")
    owner, repo = parts[0], parts[1]
    if repo.endswith(".git"):
        repo = repo[:-4]
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", owner) or not re.fullmatch(r"[A-Za-z0-9_.-]+", repo):
        raise ValueError("仓库名含非法字符")
    return f"{owner}/{repo}"


def fetch_releases(repo: str, token: str = "", proxy: str = "", include_prerelease: bool = False, limit: int = 10) -> list[dict[str, Any]]:
    data = api_get(f"/repos/{repo}/releases?per_page={limit}", token=token, proxy=proxy)
    if not isinstance(data, list):
        raise ValueError("接口返回异常")
    out = []
    for r in data:
        if r.get("draft"):
            continue
        if r.get("prerelease") and not include_prerelease:
            continue
        out.append(r)
    return out


def fetch_latest(repo: str, token: str = "", proxy: str = "", include_prerelease: bool = False) -> dict[str, Any] | None:
    """取最新版本。默认用 /releases/latest（响应小、更快），需要预发布时才拉列表。"""
    if include_prerelease:
        releases = fetch_releases(repo, token, proxy, True, limit=5)
        return releases[0] if releases else None
    try:
        data = api_get(f"/repos/{repo}/releases/latest", token=token, proxy=proxy, timeout=15)
    except NetError as e:
        if "404" in str(e):
            raise NetError("这个仓库还没有发布正式版本（Release）") from e
        raise
    return data if isinstance(data, dict) else None


def tag_of(release: dict[str, Any]) -> str:
    return str(release.get("tag_name") or release.get("name") or "").strip()


def newest_prerelease(repo: str, token: str = "", proxy: str = "",
                      newer_than: str = "") -> str:
    """找有没有比 newer_than 更新的预发布版本，没有就返回空串。

    有些作者把新版本全标成 pre-release（比如 larp），只看 /releases/latest
    会一直停在旧正式版，界面上容易让人误解。
    """
    try:
        releases = fetch_releases(repo, token, proxy, True, limit=8)
    except (NetError, ValueError):
        return ""
    for r in releases:
        if not r.get("prerelease"):
            continue
        t = tag_of(r)
        if not t:
            continue
        if not newer_than or is_newer(t, newer_than):
            return t
    return ""


def verify_repo(repo: str, token: str = "", proxy: str = "") -> tuple[bool, str, dict[str, Any]]:
    """保存前校验仓库能不能真的用：存在、能访问、有 Release、有可下载文件。

    返回 (是否可用, 不可用原因, 附加信息)。
    """
    try:
        info = api_get(f"/repos/{repo}", token=token, proxy=proxy, timeout=15)
    except NetError as e:
        msg = str(e)
        if "404" in msg:
            return False, (f"仓库 {repo} 不存在，或者 owner/repo 写错了"
                           "（大小写、连字符都要对上）。"), {}
        if "额度" in msg:
            return False, msg, {"retry": True}
        if "（401）" in msg or "（403）" in msg:
            return False, f"访问被拒绝：{msg}\n如果是私有仓库，需要在「设置 → 网络」里填 Token。", {
                "retry": True}
        return False, f"连不上 GitHub：{msg}", {"retry": True}
    if not isinstance(info, dict) or info.get("message") == "Not Found":
        return False, f"仓库 {repo} 不存在（GitHub 返回 Not Found）。", {}
    if info.get("private") and not token:
        return False, f"{repo} 是私有仓库，需要在「设置 → 网络」里填 Token 才能访问。", {}

    extra = {"full_name": info.get("full_name", repo),
             "stars": info.get("stargazers_count", 0)}
    try:
        rel = fetch_latest(repo, token, proxy)
    except NetError as e:
        msg = str(e)
        if "还没有发布正式版本" in msg:
            return False, (f"{repo} 能访问，但作者还没发布过 Release"
                           "（可能只有源码，没有打包好的安装文件），暂时无法跟踪更新。"), extra
        return False, f"查询 Release 失败：{msg}", dict(extra, retry=True)

    if not rel:
        return False, f"{repo} 能访问，但没找到可用的 Release，暂时无法跟踪更新。", extra
    if not (rel.get("assets") or []):
        return False, (f"{repo} 的最新版本 {tag_of(rel)} 里没有可下载的安装包"
                       "（作者可能只提供源码），装不了。"), extra
    extra["tag"] = tag_of(rel)
    extra["assets"] = len(rel.get("assets") or [])
    return True, "", extra


def _score(name: str) -> int:
    low = name.lower()
    score = 0
    if low.endswith(".zip"):
        score += 60          # 便携包优先，回滚最干净
    elif low.endswith(".exe"):
        score += 45
    elif low.endswith(".msi"):
        score += 40
    elif low.endswith((".7z", ".rar")):
        score += 30
    else:
        score -= 50
    if any(h in low for h in ("setup", "installer", "install")):
        score += 6
    if any(h in low for h in ("portable", "noinstall")):
        score += 8
    if "win64" in low or "x64" in low or "x86_64" in low or "amd64" in low:
        score += 12
    if "win32" in low or "386" in low:
        score += 4
    if any(h in low for h in WIN_HINTS):
        score += 6
    if any(b in low for b in BAD_HINTS):
        score -= 80
    return score


def pick_asset(release: dict[str, Any], pattern: str = "") -> dict[str, Any] | None:
    """挑一个最适合 Windows 的安装包；pattern 是用户指定的文件名片段（正则或普通文本）。"""
    assets = release.get("assets") or []
    if not assets:
        return None
    if pattern.strip():
        try:
            rx = re.compile(pattern.strip(), re.I)
        except re.error:
            rx = re.compile(re.escape(pattern.strip()), re.I)
        hit = [a for a in assets if rx.search(a.get("name", ""))]
        if hit:
            return max(hit, key=lambda a: _score(a.get("name", "")))
    scored = sorted(assets, key=lambda a: _score(a.get("name", "")), reverse=True)
    best = scored[0]
    return best if _score(best.get("name", "")) > 0 else None


def asset_kind(name: str) -> str:
    low = name.lower()
    if low.endswith(".zip"):
        return "portable"
    if low.endswith((".7z", ".rar")):
        return "archive"
    if low.endswith((".exe", ".msi")):
        return "installer"
    return "other"


VER_RE = re.compile(r"\d+(?:\.\d+)*")


def parse_version(tag: str) -> tuple[int, ...]:
    m = VER_RE.search(tag or "")
    if not m:
        return (0,)
    return tuple(int(x) for x in m.group(0).split("."))


def is_newer(new_tag: str, old_tag: str) -> bool:
    """新版是否比本地版本新；本地为空视为需要安装。"""
    if not old_tag:
        return True
    if new_tag == old_tag:
        return False
    nv, ov = parse_version(new_tag), parse_version(old_tag)
    if nv != ov:
        return nv > ov
    return new_tag != old_tag  # 版本号相同但 tag 不同，按有更新处理


def index_in_releases(releases: list[dict[str, Any]], tag: str) -> int:
    for i, r in enumerate(releases):
        if tag_of(r) == tag:
            return i
    return -1