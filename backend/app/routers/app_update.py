"""App 版本检查与远程更新

Android 自更新发布物放在 FILES_DIR/releases/android/ 下（通过 /files 静态托管）：

- tulipagent-<versionName>-<versionCode>.apk
- latest.json（由 scripts/publish_apk.sh 生成）::

    {
      "version_code": 2,
      "version_name": "1.1",
      "apk": "tulipagent-1.1-2.apk",
      "sha256": "<apk 的 sha256>",
      "size": 12345678,
      "changelog": ["支持应用内更新"],
      "force": false,
      "min_version_code": 1
    }

客户端启动时带上当前 versionCode 请求 GET /api/app/update，有新版本则下载 APK 并调起系统安装器。
"""
import json
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel

from ..config import get_settings

router = APIRouter(prefix="/api/app", tags=["应用更新"])

_SUPPORTED_PLATFORMS = {"android", "harmony"}
_SAFE_FILENAME = re.compile(r"^[A-Za-z0-9._-]+$")


class AppUpdateInfo(BaseModel):
    """版本检查结果"""

    has_update: bool
    version_code: int = 0
    version_name: str = ""
    apk_url: str | None = None
    sha256: str | None = None
    size: int | None = None
    changelog: list[str] = []
    force: bool = False


def _normalize_changelog(raw) -> list[str]:
    if isinstance(raw, list):
        return [str(item).strip() for item in raw if str(item).strip()]
    if isinstance(raw, str):
        return [line.strip() for line in raw.splitlines() if line.strip()]
    return []


def _load_manifest(release_dir: Path) -> dict | None:
    manifest_path = release_dir / "latest.json"
    if not manifest_path.is_file():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return manifest if isinstance(manifest, dict) else None


@router.get("/update", response_model=AppUpdateInfo)
async def check_app_update(
    response: Response,
    platform: str = Query("android", description="客户端平台：android / harmony"),
    version_code: int = Query(0, ge=0, description="客户端当前 versionCode"),
):
    """检查是否有新版本（无需登录）。"""
    response.headers["Cache-Control"] = "no-store"

    if platform not in _SUPPORTED_PLATFORMS:
        raise HTTPException(status_code=404, detail="不支持的平台")

    release_dir = Path(get_settings().FILES_DIR) / "releases" / platform
    manifest = _load_manifest(release_dir)
    if manifest is None:
        return AppUpdateInfo(has_update=False)

    try:
        latest_code = int(manifest.get("version_code") or 0)
    except (TypeError, ValueError):
        return AppUpdateInfo(has_update=False)

    if latest_code <= version_code:
        return AppUpdateInfo(has_update=False)

    apk_name = str(manifest.get("apk") or "")
    if not apk_name or not _SAFE_FILENAME.match(apk_name):
        return AppUpdateInfo(has_update=False)
    apk_path = release_dir / apk_name
    if not apk_path.is_file():
        return AppUpdateInfo(has_update=False)

    force = bool(manifest.get("force", False))
    min_version_code = manifest.get("min_version_code")
    if min_version_code is not None:
        try:
            if version_code < int(min_version_code):
                force = True
        except (TypeError, ValueError):
            pass

    return AppUpdateInfo(
        has_update=True,
        version_code=latest_code,
        version_name=str(manifest.get("version_name") or ""),
        apk_url=f"/files/releases/{platform}/{apk_name}",
        sha256=str(manifest.get("sha256") or "") or None,
        size=apk_path.stat().st_size,
        changelog=_normalize_changelog(manifest.get("changelog")),
        force=force,
    )
