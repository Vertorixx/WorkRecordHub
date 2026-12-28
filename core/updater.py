"""安装器在线更新：检查版本、下载安装器并进行完整性校验。

远程 version.json 至少包含：
  { "version": "1.2.0", "download_url": "...", "changelog": "..." }
自动安装还要求提供 64 位十六进制 sha256；size 为可选的字节数。

更新地址从设置 update.remote_url 读取；未配置时不做任何网络请求。
"""
import hashlib
import json
import os
import re
import tempfile
import time
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlparse

from config.settings import AppSettings
from version import get_version


_TIMEOUT = 10  # seconds
_CHUNK_SIZE = 64 * 1024
_MAX_INSTALLER_SIZE = 300 * 1024 * 1024
_MAX_METADATA_SIZE = 1024 * 1024
# 下载中断时的自动重试次数（不含首次）
_MAX_RETRIES = 2
# 每次重试前的等待秒数（线性退避：2s、4s）
_RETRY_BACKOFF_SECONDS = (2, 4)


@dataclass(frozen=True)
class UpdateInfo:
    has_update: bool
    version: str
    changelog: str
    download_url: str
    sha256: str = ""
    size: int = 0


class DownloadCancelled(RuntimeError):
    """用户主动取消下载。"""


def get_remote_url() -> str:
    """更新信息地址（设置 update.remote_url）。未配置时返回空串。"""
    return (AppSettings().get("update.remote_url", "") or "").strip()


def _validate_url(url: str):
    """正式更新必须使用 HTTPS；本机回环 HTTP 仅用于自动化测试。"""
    parsed = urlparse(url)
    if parsed.scheme == "https":
        return
    if parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost", "::1"}:
        return
    raise ValueError("update URL must use HTTPS")


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """在跟随跳转前验证目标，避免 HTTPS 被降级为公网 HTTP。"""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _urlopen(req):
    return urllib.request.build_opener(_SafeRedirectHandler).open(req, timeout=_TIMEOUT)


def _fetch_remote(url: str) -> dict:
    """读取远程 version.json，并限制元数据大小。"""
    _validate_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": "WorkRecordHub-Updater"})
    with _urlopen(req) as resp:
        _validate_url(resp.geturl())
        data = resp.read(_MAX_METADATA_SIZE + 1)
    if len(data) > _MAX_METADATA_SIZE:
        raise ValueError("update metadata is too large")
    result = json.loads(data.decode("utf-8"))
    if not isinstance(result, dict):
        raise ValueError("update metadata must be a JSON object")
    return result


def check_update(remote_url: str = None) -> UpdateInfo:
    """检查更新；地址未配置、元数据无效或请求失败时抛出异常。"""
    from packaging.version import Version, InvalidVersion

    url = (remote_url or get_remote_url()).strip()
    if not url:
        raise RuntimeError("update URL is not configured")

    remote = _fetch_remote(url)
    remote_ver_raw = str(remote.get("version", "0"))
    try:
        local_ver = Version(get_version())
        remote_ver = Version(remote_ver_raw)
    except InvalidVersion as exc:
        raise ValueError("invalid version in update metadata") from exc

    try:
        size = max(0, int(remote.get("size", 0) or 0))
    except (TypeError, ValueError):
        size = 0
    return UpdateInfo(
        has_update=remote_ver > local_ver,
        version=remote_ver_raw,
        changelog=str(remote.get("changelog", "") or ""),
        download_url=str(remote.get("download_url", "") or "").strip(),
        sha256=str(remote.get("sha256", "") or "").strip().lower(),
        size=size,
    )


def update_download_dir() -> str:
    """安装器下载目录，不放在程序目录中，避免覆盖安装时丢失。"""
    root = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(root, "WorkRecordHub", "updates")


def _file_sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(_CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _download_with_resume(info: UpdateInfo, part_path: str,
                          progress_callback=None, cancel_event=None) -> int:
    """单次下载到 part_path，支持 Range 断点续传，返回本次累计接收字节数。

    - 若 part_path 已存在，发送 Range: bytes=<existing>- 从断点续传
    - 服务器不支持 Range（返回 200 而不是 206）时，从头覆盖写
    - 网络中断时抛异常，由外层重试循环捕获
    """
    existing = os.path.getsize(part_path) if os.path.isfile(part_path) else 0
    # 已经下满了就不再请求
    if info.size and existing >= info.size:
        return existing

    headers = {"User-Agent": "WorkRecordHub-Updater"}
    if existing > 0:
        headers["Range"] = f"bytes={existing}-"
    req = urllib.request.Request(info.download_url, headers=headers)

    with _urlopen(req) as resp:
        _validate_url(resp.geturl())
        status = getattr(resp, "status", 200)
        # 服务器不支持 Range（返回 200），放弃断点，从头写
        if existing > 0 and status == 200:
            existing = 0
            mode = "wb"
        else:
            mode = "ab"

        try:
            total = int(resp.headers.get("Content-Length") or 0)
        except ValueError:
            total = 0
        # 带 Range 请求时 Content-Length 是剩余字节数；总大小以 info.size 为准
        expected_total = info.size or (existing + total)

        if expected_total > _MAX_INSTALLER_SIZE:
            raise ValueError("update installer exceeds the size limit")
        if info.size and total and (existing + total) != info.size and status == 206:
            raise ValueError("update installer Content-Length mismatch")

        if progress_callback:
            progress_callback(existing, expected_total)

        received = existing
        with open(part_path, mode) as f:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise DownloadCancelled()
                chunk = resp.read(_CHUNK_SIZE)
                if not chunk:
                    break
                received += len(chunk)
                if received > _MAX_INSTALLER_SIZE:
                    raise ValueError("update installer exceeds the size limit")
                if info.size and received > info.size:
                    raise ValueError("update installer exceeds the declared size")
                f.write(chunk)
                if progress_callback:
                    progress_callback(received, expected_total)
    return received


def download_installer(info: UpdateInfo, directory: str = None,
                       progress_callback=None, cancel_event=None) -> str:
    """下载并校验安装器，成功后返回正式文件路径。

    - 已下载且校验通过的安装器直接复用
    - 网络中断时自动重试最多 _MAX_RETRIES 次，支持断点续传
    - 文件先写入 .part；取消、大小不符或 SHA256 不符时均不替换正式文件
    """
    if not info.download_url:
        raise ValueError("update download URL is empty")
    if not re.fullmatch(r"[0-9a-f]{64}", info.sha256 or ""):
        raise ValueError("a valid SHA256 is required for automatic update")
    if info.size > _MAX_INSTALLER_SIZE:
        raise ValueError("update installer exceeds the size limit")
    _validate_url(info.download_url)

    directory = directory or update_download_dir()
    os.makedirs(directory, exist_ok=True)
    safe_version = re.sub(r"[^0-9A-Za-z._-]", "_", info.version) or "latest"
    final_path = os.path.join(directory, f"WorkRecordHubSetup-{safe_version}.exe")
    part_path = final_path + ".part"

    # 已下载且校验通过的安装器可以直接复用。
    if os.path.isfile(final_path):
        if (not info.size or os.path.getsize(final_path) == info.size) \
                and _file_sha256(final_path) == info.sha256:
            if progress_callback:
                progress_callback(info.size, info.size)
            return final_path

    last_error = None
    for attempt in range(_MAX_RETRIES + 1):
        try:
            received = _download_with_resume(
                info, part_path, progress_callback, cancel_event
            )
            # 校验大小
            if info.size and received != info.size:
                raise ValueError(
                    f"update installer size mismatch "
                    f"(expected {info.size}, got {received})"
                )
            # 校验哈希
            if _file_sha256(part_path) != info.sha256:
                raise ValueError("update installer SHA256 mismatch")
            # 全部通过，原子替换
            os.replace(part_path, final_path)
            return final_path
        except DownloadCancelled:
            # 用户主动取消，不重试
            raise
        except Exception as exc:
            last_error = exc
            # 最后一次重试不再等待
            if attempt >= _MAX_RETRIES:
                break
            # 等待退避后继续，part 文件保留以便断点续传
            backoff = _RETRY_BACKOFF_SECONDS[
                min(attempt, len(_RETRY_BACKOFF_SECONDS) - 1)
            ]
            if cancel_event is not None:
                # 退避期间也要响应取消
                try:
                    cancel_event.wait(timeout=backoff)
                except Exception:
                    pass
                if cancel_event.is_set():
                    raise DownloadCancelled()
            else:
                time.sleep(backoff)

    # 重试用尽，清理 part 文件
    try:
        os.remove(part_path)
    except FileNotFoundError:
        pass
    raise last_error
