"""The server also serves the compiled front, at the same address as the API (ticket 18)."""

import pytest
from fastapi import FastAPI

from app import static
from app.config import Settings

from .conftest import make_settings


@pytest.fixture
def front(tmp_path):
    root = tmp_path / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text('<!doctype html><div id="root"></div><script src="./assets/app-abc123.js"></script>')
    (root / "assets" / "app-abc123.js").write_text("console.log('front')")
    (root / "favicon.svg").write_text("<svg/>")
    return root


@pytest.fixture
def settings(neo4j_ready, front):
    """Every test here (but the ones that parametrize their own) runs against a server that has a front build."""
    return make_settings(web_dist=str(front))


def test_the_root_is_the_front(client):
    page = client.get("/")

    assert page.status_code == 200
    assert 'id="root"' in page.text
    assert page.headers["content-type"].startswith("text/html")


def test_the_api_next_to_the_front_is_unchanged(client):
    health = client.get("/api/health")

    assert health.status_code == 200
    assert "neo4j" in health.json()


def test_an_unknown_api_path_is_a_404_json_never_the_page(client):
    for method in ("get", "post", "delete"):
        answer = getattr(client, method)("/api/nope")

        assert answer.status_code == 404, method
        assert answer.headers["content-type"].startswith("application/json")
        assert 'id="root"' not in answer.text


def test_a_path_that_is_not_a_file_is_a_404_not_the_index(client):
    # The front routes by hash (#/novo), so the server never has to answer for a page path.
    assert client.get("/novo").status_code == 404
    assert client.get("/palco/ABCDEFGH").status_code == 404


def test_assets_are_cached_forever_and_the_page_is_always_revalidated(client):
    asset = client.get("/assets/app-abc123.js")
    page = client.get("/")
    icon = client.get("/favicon.svg")

    assert asset.status_code == 200
    assert "immutable" in asset.headers["cache-control"]
    assert page.headers["cache-control"] == "no-cache"
    assert icon.headers["cache-control"] == "no-cache"


def test_it_cannot_read_a_file_outside_the_front(client, front):
    (front.parent / "secret.txt").write_text("not for the web")

    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt", "/..%2fsecret.txt"):
        assert "not for the web" not in client.get(path).text, path


@pytest.mark.parametrize("settings", [make_settings(web_dist=None)])
def test_without_a_build_only_the_api_answers(client):
    assert client.get("/").status_code == 404
    assert client.get("/api/health").status_code == 200


def test_a_directory_without_index_html_is_not_mounted(tmp_path):
    app = FastAPI()

    assert static.mount_front(app, str(tmp_path)) is False
    assert all(getattr(route, "name", "") != "front" for route in app.routes)


def test_the_default_allows_no_browser_origin_but_its_own(monkeypatch):
    monkeypatch.delenv("CORS_ORIGINS", raising=False)

    assert Settings().cors_origins == ()


def test_the_front_folder_is_read_from_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("WEB_DIST", str(tmp_path))

    assert Settings().web_dist == str(tmp_path)


@pytest.mark.parametrize("settings", [make_settings(cors_origins=())])
def test_a_browser_origin_gets_no_cors_permission_when_none_is_configured(client):
    answer = client.options("/api/events", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"})

    assert "access-control-allow-origin" not in answer.headers
