"""How pages and pictures reach a browser: compressed, cacheable on a hosted server, and light."""
import gzip
import http.client
import os
from threading import Thread
from http.server import ThreadingHTTPServer

import pytest
from PIL import Image

from upset import research_app


@pytest.fixture
def server(tmp_path, monkeypatch):
    media = tmp_path / "media"
    media.mkdir()
    Image.new("RGB", (1254, 1254), "red").save(media / "a.png")
    monkeypatch.setattr(research_app, "ROSTER", {"media_dir": media, "fighters": {}, "as_of": "2026-01-01"})
    server = ThreadingHTTPServer(("127.0.0.1", 0), research_app.handler(tmp_path / "none.sqlite"))
    Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def get(server, path, method="GET", **headers):
    link = http.client.HTTPConnection(*server.server_address, timeout=10)
    link.request(method, path, headers=headers)
    answer = link.getresponse()
    body = answer.read()
    link.close()
    return answer, body


def test_local_pages_are_never_stored(server):
    answer, body = get(server, "/")
    assert answer.status == 200 and answer.headers["Cache-Control"] == "no-store" and b"?v=" not in body[:3000]


def test_hosted_pages_use_the_public_address_and_versioned_files(server, monkeypatch):
    monkeypatch.setattr(research_app, "PUBLIC_URL", "https://upset.example")
    answer, body = get(server, "/", **{"Accept-Encoding": "gzip"})
    page = gzip.decompress(body).decode()
    assert answer.headers["Content-Encoding"] == "gzip" and len(body) < len(page) / 3
    assert 'rel="canonical" href="https://upset.example/"' in page and "127.0.0.1" not in page[:3000]
    version = research_app.web_version()
    assert f"/web/research_fonts.css?v={version}" in page
    answer, _ = get(server, f"/web/research_fonts.css?v={version}")
    assert "immutable" in answer.headers["Cache-Control"]


def test_belts_and_portraits_are_light(server):
    answer, body = get(server, "/assets/belt-flyweight.png")
    assert answer.headers["Content-Type"] == "image/webp" and len(body) < 80_000
    folder = research_app.ROSTER["media_dir"].parent / "web" / "media"
    folder.mkdir(parents=True)
    Image.new("RGB", (800, 800), "blue").save(folder / "a.webp")
    assert get(server, "/media/a.png")[0].headers["Content-Type"] == "image/webp"
    os.utime(folder / "a.webp", (1, 1))        # a newer original wins over an old light copy
    assert get(server, "/media/a.png")[0].headers["Content-Type"] == "image/png"


def test_head_and_failures_answer_cleanly(server):
    answer, body = get(server, "/web/research_base.css", "HEAD")
    assert answer.status == 200 and int(answer.headers["Content-Length"]) > 1000 and body == b""
    answer, body = get(server, "/api/meta")        # no database here
    assert answer.status == 500 and b"Something went wrong" in body
    assert get(server, "/media/../secret.png")[0].status == 404
