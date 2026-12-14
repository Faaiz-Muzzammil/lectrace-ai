"""Request guards: host names, cross-site writes, body size, response headers, archive and path checks."""

from __future__ import annotations

import zipfile

import pytest
from fastapi.testclient import TestClient

from lectrace.api import create_app
from lectrace.ingest.parsers import MAX_ZIP_UNPACKED, ParseError, check_zip_size
from lectrace.knowledge.embeddings import HashEmbedder
from lectrace.security import host_name, inside, is_loopback

from .conftest import make_settings

COURSE = {"code": "SEC-101", "title": "Security"}


@pytest.fixture
def client(tmp_path):
    app = create_app(make_settings(tmp_path), backend=None, embedder=HashEmbedder(), inline_jobs=True)
    with TestClient(app) as c:
        yield c


def test_unknown_host_is_refused(client):
    assert client.get("/api/health", headers={"host": "rebind.attacker.example"}).status_code == 400
    assert client.get("/api/health", headers={"host": "127.0.0.1:8000"}).status_code == 200
    assert client.get("/api/health", headers={"host": "[::1]:8000"}).status_code == 200


def test_cross_site_write_is_refused(client):
    r = client.post("/api/courses", json=COURSE, headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    assert client.post("/api/courses", json=COURSE, headers={"origin": "null"}).status_code == 403
    r = client.post("/api/courses", json=COURSE, headers={"sec-fetch-site": "cross-site"})
    assert r.status_code == 403
    assert client.get("/api/courses").json() == []


def test_web_app_and_local_tools_may_write(client):
    r = client.post("/api/courses", json=COURSE, headers={"origin": "http://localhost:3000"})
    assert r.status_code == 201, r.text
    assert client.post("/api/courses", json={**COURSE, "term": "Fall"}).status_code == 201  # no Origin: a local script


def test_oversized_body_is_refused_before_parsing(client):
    big = b"x" * (5 * 1024 * 1024)  # over the 4 MB default for non-upload requests
    r = client.post("/api/courses", content=big, headers={"content-type": "application/json"})
    assert r.status_code == 413


def test_security_headers_and_request_id(client):
    r = client.get("/api/health", headers={"x-request-id": "abcdef123456"})
    assert r.headers["x-request-id"] == "abcdef123456"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    # A malformed id is replaced, never echoed.
    assert client.get("/api/health", headers={"x-request-id": "<script>"}).headers["x-request-id"] != "<script>"


def test_zip_bomb_is_refused():
    info = zipfile.ZipInfo("word/document.xml")
    info.file_size = MAX_ZIP_UNPACKED + 1
    with pytest.raises(ParseError):
        check_zip_size([info], packed=10 * 1024**2, ext=".docx")
    dense = zipfile.ZipInfo("word/document.xml")
    dense.file_size = 500 * 1024**2  # 500 MB out of 1 MB
    with pytest.raises(ParseError):
        check_zip_size([dense], packed=1024**2, ext=".docx")
    normal = zipfile.ZipInfo("ppt/media/image1.png")
    normal.file_size = 30 * 1024**2
    check_zip_size([normal], packed=28 * 1024**2, ext=".pptx")


def test_host_helpers_and_path_containment(tmp_path):
    assert host_name("LocalHost:8000") == "localhost"
    assert host_name("[::1]:8000") == "::1"
    assert host_name("::1") == "::1"
    assert is_loopback("127.0.0.1") and is_loopback("::1") and not is_loopback("0.0.0.0")
    root = tmp_path / "data"
    (root / "uploads").mkdir(parents=True)
    assert inside(root / "uploads" / "a.mp4", root)
    assert not inside(root / ".." / "secret.txt", root)
