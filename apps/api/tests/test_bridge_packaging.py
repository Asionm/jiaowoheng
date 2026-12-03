"""Release defaults must match the deployment, never silently use loopback."""

import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "package_bridge", Path(__file__).resolve().parents[3] / "scripts/package_bridge.py"
)
packaging = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(packaging)


def test_deployment_origin_and_override(tmp_path):
    source = tmp_path / ".env"
    source.write_text('PUBLIC_ORIGIN="http://192.0.2.14:5174"\n', encoding="utf-8")
    resolve = packaging.deployment_url
    assert resolve(environ={}, env_file=source) == "http://192.0.2.14:5174/api/v1"
    assert resolve(environ={"PUBLIC_ORIGIN": "https://demo.example"}, env_file=source) == (
        "https://demo.example/api/v1"
    )
    assert resolve("https://other.example/api/v1/", environ={}, env_file=source) == (
        "https://other.example/api/v1"
    )


@pytest.mark.parametrize(
    "value",
    [
        "",
        "ftp://example.test",
        "http://user:secret@example.test",
        "http://example.test/other",
        "http://example.test/?token=secret",
        "http://example.test/#fragment",
        "http://example.test:bad",
    ],
)
def test_bad_or_missing_release_origin_is_rejected(tmp_path, value):
    with pytest.raises(ValueError):
        packaging.deployment_url(value, environ={}, env_file=tmp_path / "absent")
