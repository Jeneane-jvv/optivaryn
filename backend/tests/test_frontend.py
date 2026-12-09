"""Serving the built Angular application from the API's origin."""

from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

INDEX = b"<!doctype html><title>app shell</title>"
SCRIPT = "/* static serving fixture */"


@pytest.fixture
def build_dir(tmp_path: Path) -> Path:
    build = tmp_path / "browser"
    (build / "icons").mkdir(parents=True)
    (build / "index.html").write_bytes(INDEX)
    (build / "main-ABC123.js").write_text(SCRIPT)
    (build / "ngsw.json").write_text("{}")
    (build / "icons" / "icon-192.png").write_bytes(b"\x89PNG")
    (tmp_path / "secret.txt").write_text("outside the build folder")
    return build


@pytest.fixture
def site(settings, build_dir):
    with TestClient(create_app(replace(settings, frontend_dir=build_dir)), base_url="http://localhost") as test_client:
        yield test_client


def test_root_serves_the_app_shell(site):
    response = site.get("/")
    assert response.status_code == 200
    assert response.content == INDEX
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"


def test_deep_link_gets_the_app_shell(site):
    response = site.get("/history/0123456789abcdef")
    assert response.status_code == 200
    assert response.content == INDEX


def test_build_files_are_served(site):
    script = site.get("/main-ABC123.js")
    assert script.status_code == 200
    assert script.text == SCRIPT
    assert "cache-control" not in script.headers  # hashed name: normal browser caching
    assert site.get("/icons/icon-192.png").content == b"\x89PNG"
    assert site.get("/ngsw.json").headers["cache-control"] == "no-cache"


def test_api_routes_still_answer(site):
    response = site.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_optional_demo_is_advertised_and_served_with_byte_ranges(site, build_dir):
    assert site.get("/api/health").json()["demo_available"] is False
    assert site.get("/optivaryn-demo.mp4").status_code == 404

    (build_dir / "optivaryn-demo.mp4").write_bytes(b"0123456789")
    assert site.get("/api/health").json()["demo_available"] is True
    response = site.get("/optivaryn-demo.mp4", headers={"Range": "bytes=2-4"})
    assert response.status_code == 206
    assert response.headers["content-type"] == "video/mp4"
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["content-range"] == "bytes 2-4/10"
    assert response.content == b"234"


def test_unknown_api_path_keeps_the_json_404(site):
    for path in ("/api", "/api/nothing-here"):
        response = site.get(path)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "NOT_FOUND"


@pytest.mark.parametrize("path", ["/../secret.txt", "/%2e%2e/secret.txt", "/icons/..%2f..%2fsecret.txt"])
def test_paths_outside_the_build_folder_are_not_served(site, path):
    response = site.get(path)
    assert b"outside the build folder" not in response.content


def test_host_check_applies_to_the_app_shell(site):
    response = site.get("/", headers={"Host": "attacker.example"})
    assert response.status_code == 400


def test_without_a_build_only_the_api_is_served(client):
    assert client.get("/").status_code == 404
    assert client.get("/api/health").status_code == 200


def test_pages_carry_a_content_security_policy(site):
    policy = site.get("/lab").headers["content-security-policy"]
    directives = dict(d.strip().split(" ", 1) for d in policy.split(";"))
    assert directives["default-src"] == "'self'"  # scripts, workers, images, fonts, API calls: same origin only
    assert "img-src" not in directives  # previews are same-origin API URLs; no blob/data decoder is used
    assert "script-src" not in directives  # so no inline or third-party script is allowed
    assert directives["style-src"] == "'self' 'unsafe-inline'"  # Angular inserts component <style> elements
    assert directives["object-src"] == "'none'"
    assert directives["base-uri"] == "'self'"
    assert directives["frame-ancestors"] == "'none'"


def test_third_party_api_docs_pages_are_not_served(site):
    for path in ("/docs", "/redoc"):
        response = site.get(path)
        assert b"swagger" not in response.content.lower() and b"redoc" not in response.content.lower()
        assert response.content == INDEX  # an ordinary app path now
    schema = site.get("/api/openapi.json")
    assert schema.status_code == 200 and schema.json()["info"]["title"] == "Optivaryn API"
    assert schema.headers["cache-control"] == "no-store"
    assert site.get("/openapi.json").content == INDEX


def test_api_responses_forbid_rendering_as_a_page(site):
    response = site.get("/api/health")
    assert response.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"


def test_icon_notice_is_served_with_browser_assets(site, build_dir):
    (build_dir / "icon-licenses.txt").write_text("ISC License and MIT License")
    response = site.get("/icon-licenses.txt")
    assert response.status_code == 200
    assert response.text == "ISC License and MIT License"
    assert response.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("path", ["/%2e%2e%2fsecret.txt", "/%2e%2e%5csecret.txt", "/C:%5csecret.txt"])
def test_ambiguous_asset_paths_are_rejected(site, path):
    response = site.get(path)
    assert response.status_code == 404
    assert b"outside the build folder" not in response.content


def test_static_symlink_and_shell_cannot_escape_build(site, build_dir):
    secret = build_dir.parent / "secret.txt"
    link = build_dir / "escape.txt"
    try:
        link.symlink_to(secret)
    except (OSError, NotImplementedError):
        pytest.skip("Creating symbolic links is unavailable for this account")
    assert b"outside the build folder" not in site.get("/escape.txt").content
    index = build_dir / "index.html"
    index.unlink()
    index.symlink_to(secret)
    for url in ("/", "/lab", "/index.html"):
        response = site.get(url)
        assert response.status_code == 404
        assert b"outside the build folder" not in response.content


@pytest.mark.parametrize("directory", ["data_dir", "models_dir"])
def test_private_storage_cannot_overlap_frontend_build(settings, build_dir, directory):
    with pytest.raises(ValueError, match="must not overlap"):
        create_app(replace(settings, frontend_dir=build_dir, **{directory: build_dir / "private"}))
