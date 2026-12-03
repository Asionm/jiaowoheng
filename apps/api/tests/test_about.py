import json

from fastapi.testclient import TestClient

from app.main import app


def _write_release(path, version: str) -> None:
    path.write_text(
        json.dumps(
            {
                "app_name": "交我衡",
                "latest_version": version,
                "min_supported_version": version,
                "download_url": "/downloads/jiawoheng.apk",
                "features": [{"title": "功能", "description": "说明"}],
                "changelog": [{"version": version, "released_at": "2026-11-19", "notes": ["n"]}],
            }
        ),
        "utf-8",
    )


def test_about_app_is_public_and_matches_deployed_release():
    with TestClient(app) as client:
        response = client.get("/api/v1/about/app")
        assert response.status_code == 200
        assert response.headers["x-request-id"]
        data = response.json()
        assert data["app_name"] == "交我衡"
        # 无需登录即可读取；内容来自随应用部署的发布清单。
        assert data["changelog"][0]["version"] == data["latest_version"]
        assert data["download_url"].endswith(".apk")
        assert data["features"] and all(f["title"] and f["description"] for f in data["features"])


def test_about_content_hot_reloads_without_restart(monkeypatch, tmp_path):
    from app.modules.about.application import service

    path = tmp_path / "app_release.json"
    _write_release(path, "0.1.0")
    monkeypatch.setattr(service, "_content_path", lambda: path)
    service._cache["mtime"] = None

    first = service.load_release()
    assert first.latest_version == "0.1.0"
    assert service.load_release() is first

    # 改动发布清单文件后接口立即拿到新版本号，这就是热更新路径。
    _write_release(path, "0.2.0")
    second = service.load_release()
    assert second is not first
    assert second.latest_version == "0.2.0"
