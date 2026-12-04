"""Link unfurlers can discover public artwork without cookies or JavaScript."""

import struct
from html.parser import HTMLParser
from urllib.parse import urlparse

import pytest
from fastapi.testclient import TestClient

from ontoreview_web.app import create_app
from ontoreview_web.settings import Settings


class PageMetadata(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta = {}
        self.links = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta":
            key = attrs.get("property", attrs.get("name"))
            if key:
                assert key not in self.meta, f"Duplicate metadata: {key}"
                self.meta[key] = attrs.get("content")
        elif tag == "link":
            self.links.append(attrs)


@pytest.fixture
def client():
    settings = Settings(
        database_url="postgresql://unused:unused@localhost/unused",
        session_secret="sharing-test-secret-" * 4,
        public_origins=["https://ontoreview.net", "https://ontoreview.org"],
    )
    # No lifespan or database is needed for public metadata and static artwork.
    client = TestClient(create_app(settings), base_url="https://ontoreview.net")
    yield client
    client.close()


def png_size(content):
    assert content[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", content[16:24])


@pytest.mark.parametrize("origin", ["https://ontoreview.net", "https://ontoreview.org"])
@pytest.mark.parametrize("route", ["/", "/about", "/imprint", "/app"])
def test_link_preview_is_in_public_html(client, origin, route):
    response = client.get(origin + route, headers={"User-Agent": "facebookexternalhit/1.1"})
    assert response.status_code == 200
    head = PageMetadata()
    head.feed(response.text.split("</head>", 1)[0])
    meta = head.meta
    assert meta["og:type"] == "website"
    assert meta["og:site_name"] == "OntoReview"
    assert meta["og:url"] == "https://ontoreview.net" + route
    assert meta["og:title"] and meta["og:description"]
    assert meta["twitter:card"] == "summary_large_image"
    for field in ["title", "description", "image", "image:alt"]:
        assert meta[f"twitter:{field}"] == meta[f"og:{field}"]
    canonical = [link["href"] for link in head.links if link["rel"] == "canonical"]
    assert canonical == [meta["og:url"]]
    assert meta["og:image"] == meta["og:image:secure_url"]
    url = urlparse(meta["og:image"])
    assert url.scheme == "https" and url.hostname == "ontoreview.net"
    assert "20261204" in url.path
    image = client.get(meta["og:image"])
    assert image.status_code == 200
    assert image.headers["content-type"] == meta["og:image:type"] == "image/png"
    assert png_size(image.content) == (int(meta["og:image:width"]), int(meta["og:image:height"]))
    assert png_size(image.content) == (1200, 630)
    assert len(image.content) < 300_000
    assert client.head(meta["og:image"]).status_code == 200
    icons = [link for link in head.links if link["rel"] in {"icon", "apple-touch-icon"}]
    assert {link.get("type") for link in icons if link["rel"] == "icon"} == {
        "image/svg+xml",
        "image/png",
        "image/x-icon",
    }
    for icon in icons:
        assert "20261204" in icon["href"]
        result = client.get(origin + icon["href"])
        assert result.status_code == 200
        if icon["rel"] == "apple-touch-icon":
            assert png_size(result.content) == (180, 180)
        elif icon["type"] == "image/png":
            assert png_size(result.content) == (96, 96)


def test_favicon_fallbacks_match_the_current_brand(client):
    icon = client.get("/favicon.ico")
    assert icon.status_code == 200
    assert icon.headers["content-type"] == "image/x-icon"
    assert icon.content == client.get("/landing/assets/favicon-20261204.ico").content
    assert struct.unpack_from("<HHH", icon.content) == (0, 1, 4)
    for index, size in enumerate([16, 32, 48, 64]):
        entry = 6 + 16 * index
        assert icon.content[entry : entry + 2] == bytes([size, size])
        length, offset = struct.unpack_from("<II", icon.content, entry + 8)
        assert png_size(icon.content[offset : offset + length]) == (size, size)
    for route in ["/favicon.ico", "/apple-touch-icon.png", "/presentation/favicon.svg"]:
        assert client.head(route).status_code == 200
        assert client.get(route).headers["cache-control"] == "no-store"
    assert png_size(client.get("/apple-touch-icon.png").content) == (180, 180)
    mark = client.get("/landing/assets/icon.svg").content
    for route in [
        "/presentation/favicon.svg",
        "/landing/assets/favicon.svg",
        "/landing/assets/favicon-20261204.svg",
    ]:
        assert client.get(route).content == mark
