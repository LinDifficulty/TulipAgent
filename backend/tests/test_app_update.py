"""App 自更新接口测试"""
import hashlib
import json
from pathlib import Path

import pytest

from backend.app.config import get_settings

FAKE_APK = b"fake-apk-content"


@pytest.fixture
def release_dir(tmp_path: Path, monkeypatch):
    """把 FILES_DIR 指向临时目录，并创建 android 发布目录"""
    monkeypatch.setattr(get_settings(), "FILES_DIR", str(tmp_path))
    directory = tmp_path / "releases" / "android"
    directory.mkdir(parents=True)
    return directory


def _write_release(release_dir: Path, **overrides) -> Path:
    apk = release_dir / "tulipagent-1.1-2.apk"
    apk.write_bytes(FAKE_APK)
    manifest = {
        "version_code": 2,
        "version_name": "1.1",
        "apk": apk.name,
        "sha256": hashlib.sha256(FAKE_APK).hexdigest(),
        "size": len(FAKE_APK),
        "changelog": ["支持应用内更新", "修复若干问题"],
        "force": False,
    }
    manifest.update(overrides)
    (release_dir / "latest.json").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )
    return apk


async def test_no_manifest_returns_no_update(client, release_dir):
    res = await client.get(
        "/api/app/update", params={"platform": "android", "version_code": 1}
    )
    assert res.status_code == 200
    assert res.json()["has_update"] is False


async def test_newer_version_returns_update_info(client, release_dir):
    apk = _write_release(release_dir)
    res = await client.get(
        "/api/app/update", params={"platform": "android", "version_code": 1}
    )
    assert res.status_code == 200
    data = res.json()
    assert data["has_update"] is True
    assert data["version_code"] == 2
    assert data["version_name"] == "1.1"
    assert data["apk_url"] == "/files/releases/android/tulipagent-1.1-2.apk"
    assert data["sha256"] == hashlib.sha256(FAKE_APK).hexdigest()
    assert data["size"] == apk.stat().st_size
    assert data["changelog"] == ["支持应用内更新", "修复若干问题"]
    assert data["force"] is False


async def test_same_or_newer_installed_version_returns_no_update(client, release_dir):
    _write_release(release_dir)
    for version_code in (2, 3):
        res = await client.get(
            "/api/app/update",
            params={"platform": "android", "version_code": version_code},
        )
        assert res.json()["has_update"] is False


async def test_force_flag_and_min_version_code(client, release_dir):
    _write_release(release_dir, force=True)
    res = await client.get(
        "/api/app/update", params={"platform": "android", "version_code": 1}
    )
    assert res.json()["force"] is True

    _write_release(release_dir, force=False, min_version_code=2)
    res = await client.get(
        "/api/app/update", params={"platform": "android", "version_code": 1}
    )
    assert res.json()["force"] is True

    res = await client.get(
        "/api/app/update", params={"platform": "android", "version_code": 2}
    )
    assert res.json()["has_update"] is False


async def test_changelog_string_is_split_into_lines(client, release_dir):
    _write_release(release_dir, changelog="第一条\n\n第二条")
    res = await client.get(
        "/api/app/update", params={"platform": "android", "version_code": 1}
    )
    assert res.json()["changelog"] == ["第一条", "第二条"]


async def test_missing_apk_or_unsafe_name_returns_no_update(client, release_dir):
    _write_release(release_dir, apk="../evil.apk")
    res = await client.get(
        "/api/app/update", params={"platform": "android", "version_code": 1}
    )
    assert res.json()["has_update"] is False

    _write_release(release_dir, apk="not-exist.apk")
    res = await client.get(
        "/api/app/update", params={"platform": "android", "version_code": 1}
    )
    assert res.json()["has_update"] is False


async def test_unsupported_platform_returns_404(client, release_dir):
    res = await client.get(
        "/api/app/update", params={"platform": "windows", "version_code": 1}
    )
    assert res.status_code == 404
