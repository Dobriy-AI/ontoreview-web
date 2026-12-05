"""Public homepage and application routes keep their assets separate."""

from html.parser import HTMLParser

from fastapi.testclient import TestClient

from ontoreview_web.app import create_app
from ontoreview_web.settings import Settings


class AssetLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = set()

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name in {"src", "href", "data-image"} and value.startswith("/landing/"):
                self.paths.add(value)


def test_homepage_and_application_have_independent_routes_and_assets():
    settings = Settings(
        database_url="postgresql://unused:unused@localhost/unused",
        session_secret="public-page-test-secret-" * 3,
        public_origins=["https://ontoreview.net", "https://ontoreview.org"],
    )
    # Public static routes do not need a database or lifespan startup.
    client = TestClient(create_app(settings), base_url="https://ontoreview.net")
    for origin in settings.public_origins:
        homepage = client.get(origin + "/")
        assert homepage.status_code == 200
        assert "A clearer view of your ontologies &amp; schemas" in homepage.text
        assert 'href="/app"' in homepage.text
        assert 'href="/imprint"' in homepage.text
        assert 'href="/about"' in homepage.text
        assert "Hosted by Open Knowledge Austria" in homepage.text
        assert 'href="https://github.com/sensein/ontoreview"' in homepage.text
        assert "script-src 'self'" in homepage.headers["content-security-policy"]
        for route in ["/app", "/app/"]:
            redirect = client.get(origin + route, follow_redirects=False)
            assert redirect.status_code == 303
            assert redirect.headers["location"] == "/auth"
            application = client.get(origin + route)
            assert application.status_code == 200
            assert "Continue without an account" in application.text
            assert 'action="/auth/guest" method="post"' in application.text
            assert 'href="/auth/login"' in application.text
            assert "Sign in or create an account" in application.text
            assert "Docs, review and fixes" not in application.text
        for route in ["/imprint", "/imprint/"]:
            imprint = client.get(origin + route)
            assert imprint.status_code == 200
            assert "Open Knowledge Austria" in imprint.text
            assert 'href="mailto:office@okat.at"' in imprint.text
        assert 'href="/imprint"' in application.text
        assert 'href="/about"' in application.text
        for route in ["/about", "/about/"]:
            about = client.get(origin + route)
            assert about.status_code == 200
            assert "Daniel Dobriy" in about.text
            assert 'id="navigation"' in about.text
            for target in ["/#workflow", "/#checks", "/about", "/app"]:
                assert f'href="{target}"' in about.text
            assert 'src="/landing/navigation.js"' in about.text
            assert "IBM Research" in about.text
            assert 'href="https://github.com/sensein/ontoreview"' in about.text
        links = AssetLinks()
        links.feed(about.text)
        links.feed(imprint.text)
        links.feed(homepage.text)
        assert len(links.paths) >= 12
        for path in links.paths:
            response = client.get(origin + path)
            assert response.status_code == 200, path
            assert response.content, path
    for route in ["/", "/app", "/about", "/imprint", "/privacy", "/auth"]:
        response = client.get(route)
        assert "data-featurehub-trigger" in response.text
        assert 'src="/assets/analytics.js" defer' in response.text
        assert 'href="/assets/analytics.css"' in response.text
        assert "data-analytics-settings" in response.text
        assert 'src="/assets/feedback.js"' in response.text
        policy = response.headers["content-security-policy"]
        assert (
            "frame-src 'self' https://featurehub.dobriy.ai https://www.youtube-nocookie.com;"
            in policy
        )
        assert "script-src 'self' https://featurehub.dobriy.ai/widget.js;" in policy
        assert "connect-src 'self' https://featurehub.dobriy.ai https://matomo.dobriy.ai;" in policy
        assert "script-src 'self' 'unsafe-inline'" not in policy
    assert client.get("/privacy/").status_code == 200
    for asset in ["analytics.js", "analytics.css", "matomo.js"]:
        assert client.get("/assets/" + asset).status_code == 200
    assert client.get("/assets/feedback.js").status_code == 200
    assert client.get("/assets/feedback.css").status_code == 200
    assert client.get("/assets/app.js").status_code == 200
    assert 'id="ontology"' in client.get("/assets/index.html").text
    assert client.get("/landing/assets/not-present.svg").status_code == 404
    client.close()
