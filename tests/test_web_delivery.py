"""How pages and pictures reach a browser: compressed, cacheable on a hosted server, and light."""
import base64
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


def test_random_answers_are_never_cached(server, monkeypatch):
    monkeypatch.setattr(research_app, "PUBLIC_URL", "https://upset.example")
    draws = iter(range(100))
    monkeypatch.setattr(research_app, "route", lambda database, target: {"draw": next(draws)})
    for path in research_app.FRESH:
        first, second = get(server, path), get(server, path)
        assert first[1] != second[1] and "no-cache" in first[0].headers["Cache-Control"]
    assert get(server, "/api/meta?fresh-test")[1] == get(server, "/api/meta?fresh-test")[1]


def test_track_record_can_be_locked(server, monkeypatch):
    monkeypatch.setattr(research_app, "PUBLIC_URL", "https://upset.example")
    monkeypatch.setattr(research_app, "route", lambda database, target: {"seasons": []})
    monkeypatch.setattr(research_app, "ADMITTED", set())
    assert get(server, "/record")[0].status == 200 and get(server, "/api/record")[0].status == 200
    monkeypatch.setattr(research_app, "RECORD_LOGIN",
                        {"user": "someone", "salt": "00" * 16, "scrypt": research_app.scramble("an example", "00" * 16)})

    def login(text):
        return {"Authorization": "Basic " + base64.b64encode(text.encode()).decode()}
    answer, _ = get(server, "/record")
    assert answer.status == 401 and answer.headers["WWW-Authenticate"].startswith("Basic")
    for path in research_app.RECORD_PATHS:
        answer, body = get(server, path)
        assert answer.status == 403 and "WWW-Authenticate" not in answer.headers and b"seasons" not in body
    for wrong in ("someone:wrong", "other:an example", "nonsense"):
        assert get(server, "/api/record", **login(wrong))[0].status == 403
    answer, body = get(server, "/api/record", **login("someone:an example"))
    assert answer.status == 200 and b"seasons" in body and answer.headers["Cache-Control"] == "private, no-store"
    assert b"fetch('/api/record')" not in get(server, "/")[1]
    assert b'data-section="record"' not in get(server, "/")[1] and b"Track Record</a>" not in get(server, "/")[1]
    assert b'data-section="record"' in get(server, "/", **login("someone:an example"))[1]


def test_www_goes_to_the_main_address(server, monkeypatch):
    monkeypatch.setattr(research_app, "PUBLIC_URL", "https://upset.example")
    answer, _ = get(server, "/events?a=1", Host="www.upset.example")
    assert answer.status == 301 and answer.headers["Location"] == "https://upset.example/events?a=1"
    answer, _ = get(server, "//elsewhere.example/x", Host="www.upset.example")
    assert answer.headers["Location"] == "https://upset.example/elsewhere.example/x"
    assert get(server, "/", Host="upset.example")[0].status == 200
    assert get(server, "/", Host="healthcheck.railway.app")[0].status == 200
