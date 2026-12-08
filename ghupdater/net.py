"""网络层：GitHub API 请求、带进度的文件下载、镜像自动回退。

只用标准库，避免用户额外装依赖。
"""
from __future__ import annotations

import json
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import http.client
import gzip
from pathlib import Path
from typing import Callable

from .config import APP_VERSION

API_HOST = "https://api.github.com"
UA = f"GitHubUpdater/{APP_VERSION} (+https://github.com)"
CHUNK = 256 * 1024

ProgressCb = Callable[[int, int], None]  # (已下载, 总字节, -1 表示未知)


class Cancelled(Exception):
    """用户取消操作。"""


class NetError(Exception):
    """网络请求失败。"""


def build_opener(proxy: str = "") -> urllib.request.OpenerDirector:
    handlers: list = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    ctx = ssl.create_default_context()
    handlers.append(urllib.request.HTTPSHandler(context=ctx))
    return urllib.request.build_opener(*handlers)


def api_get(path: str, token: str = "", proxy: str = "", timeout: int = 20, retries: int = 2) -> dict | list:
    """GET GitHub API，path 形如 /repos/owner/repo/releases。网络抖动自动重试。"""
    url = path if path.startswith("http") else API_HOST + path
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/vnd.github+json",
        "Accept-Encoding": "gzip",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    if token:
        req.add_header("Authorization", f"Bearer {token}")

    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            with build_opener(proxy).open(req, timeout=timeout) as resp:
                body = resp.read()
                if (resp.headers.get("Content-Encoding") or "").lower() == "gzip":
                    body = gzip.decompress(body)
            return json.loads(body.decode("utf-8"))
        except urllib.error.HTTPError as e:
            msg = ""
            try:
                msg = json.loads(e.read().decode("utf-8")).get("message", "")
            except Exception:
                pass
            if e.code == 404:
                raise NetError(f"仓库或资源不存在（404）{msg}") from e
            if e.code in (403, 429):
                headers = e.headers or {}
                remain = (headers.get("X-RateLimit-Remaining") or "").strip()
                reset = (headers.get("X-RateLimit-Reset") or "").strip()
                if remain == "0" and reset.isdigit():
                    try:
                        hhmm = time.strftime("%H:%M", time.localtime(int(reset)))
                    except (ValueError, OSError, OverflowError):
                        hhmm = ""
                    when = f"{hhmm} 后恢复" if hhmm else "稍后恢复"
                    raise NetError(
                        f"接口额度用完（匿名 60 次/小时），{when}；"
                        "在「设置 → 网络」填 GitHub Token 可提到 5000 次/小时"
                    ) from e
                raise NetError(f"接口拒绝访问（{e.code}）{msg}") from e
            if e.code >= 500 and attempt < retries:
                last_err = e
                time.sleep(0.8 * (attempt + 1))
                continue
            raise NetError(f"请求失败（{e.code}）{msg}") from e
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError,
                http.client.HTTPException) as e:
            # IncompleteRead 属于 http.client.HTTPException，一并按抖动处理
            last_err = e
            if attempt < retries:
                time.sleep(0.8 * (attempt + 1))
                continue
        except json.JSONDecodeError as e:
            last_err = e
            if attempt < retries:
                time.sleep(0.8 * (attempt + 1))
                continue

    if isinstance(last_err, urllib.error.URLError):
        raise NetError(f"网络不可达：{last_err.reason}，可尝试在设置里切换镜像或填写代理")
    if isinstance(last_err, TimeoutError):
        raise NetError("请求超时，可尝试切换镜像或填写代理")
    raise NetError(f"请求失败：{last_err}")


def download(
    url: str,
    dest: Path,
    on_progress: ProgressCb | None = None,
    cancelled: Callable[[], bool] | None = None,
    mirror: str = "",
    proxy: str = "",
    timeout: int = 30,
) -> Path:
    """下载文件。mirror 非空时先走镜像，失败自动直连。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    candidates = []
    if mirror:
        candidates.append(mirror.rstrip("/") + "/" + url)
    candidates.append(url)

    last_err: Exception | None = None
    for idx, target in enumerate(candidates):
        try:
            return _download_one(target, dest, on_progress, cancelled, proxy, timeout)
        except Cancelled:
            raise
        except Exception as e:  # 镜像失败就换直连
            last_err = e
            if cancelled and cancelled():
                raise Cancelled()
            if idx + 1 < len(candidates):
                _safe_unlink(dest)
                continue
    raise NetError(f"下载失败：{last_err}")


def _download_one(
    url: str,
    dest: Path,
    on_progress: ProgressCb | None,
    cancelled: Callable[[], bool] | None,
    proxy: str,
    timeout: int,
) -> Path:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/octet-stream"})
    tmp = dest.with_suffix(dest.suffix + ".part")
    _safe_unlink(tmp)
    try:
        with build_opener(proxy).open(req, timeout=timeout) as resp:
            total = int(resp.headers.get("Content-Length") or -1)
            got = 0
            with open(tmp, "wb") as f:
                while True:
                    if cancelled and cancelled():
                        raise Cancelled()
                    chunk = resp.read(CHUNK)
                    if not chunk:
                        break
                    f.write(chunk)
                    got += len(chunk)
                    if on_progress:
                        on_progress(got, total)
            if total > 0 and got < total * 0.98:
                raise NetError(f"下载不完整（{got}/{total} 字节）")
        os.replace(tmp, dest)
        return dest
    except Cancelled:
        _safe_unlink(tmp)
        raise
    except Exception:
        _safe_unlink(tmp)
        raise


def _safe_unlink(p: Path) -> None:
    try:
        if p.exists():
            p.unlink()
    except OSError:
        pass


def human_size(n: int) -> str:
    if n < 0:
        return "--"
    units = ["B", "KB", "MB", "GB"]
    f = float(n)
    for u in units:
        if f < 1024 or u == units[-1]:
            return f"{f:.0f} {u}" if u == "B" else f"{f:.1f} {u}"
        f /= 1024
    return f"{f:.1f} GB"


def human_speed(byte_per_sec: float) -> str:
    return human_size(int(byte_per_sec)) + "/s"


class SpeedMeter:
    """简单的下载速度测量。"""

    def __init__(self) -> None:
        self.start = time.time()
        self.last = self.start
        self.last_bytes = 0
        self.speed = 0.0

    def update(self, got: int) -> None:
        now = time.time()
        if now - self.last >= 0.4:
            self.speed = (got - self.last_bytes) / (now - self.last)
            self.last = now
            self.last_bytes = got

    def eta(self, got: int, total: int) -> str:
        if self.speed <= 1 or total <= 0:
            return ""
        left = max(0.0, (total - got) / self.speed)
        if left < 60:
            return f"剩余 {int(left)} 秒"
        return f"剩余 {int(left // 60)} 分 {int(left % 60)} 秒"