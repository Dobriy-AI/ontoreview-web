import httpx
import pytest

from ontoreview_web.identity import IdentityUnavailable, KeycloakOrganisations
from ontoreview_web.settings import Settings


def settings(**kwargs):
    return Settings(
        database_url="postgresql://unused",
        session_secret="x" * 32,
        issuer="https://identity.example/realms/research",
        **kwargs,
    )


def test_native_keycloak_memberships_are_live_and_tokens_are_server_side():
    calls = []
    membership = [
        {"id": "org-1", "name": "Research", "enabled": True},
        {"id": "org-2", "name": "Disabled", "enabled": False},
    ]

    def respond(request):
        calls.append(request.url.path)
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "service-token", "expires_in": 60})
        assert request.headers["Authorization"] == "Bearer service-token"
        assert (
            request.url.path == "/admin/realms/research/organizations/members/alice/organizations"
        )
        return httpx.Response(200, json=membership)

    adapter = KeycloakOrganisations(
        settings(organisation_client_id="organisations", organisation_client_secret="private"),
        transport=httpx.MockTransport(respond),
    )
    try:
        assert adapter.for_user("alice") == [{"id": "org-1", "name": "Research"}]
        membership.clear()
        assert adapter.for_user("alice") == []
        assert sum(path.endswith("/token") for path in calls) == 1
        assert len(calls) == 3
    finally:
        adapter.close()


def test_membership_outage_fails_closed():
    adapter = KeycloakOrganisations(
        settings(organisation_client_id="organisations", organisation_client_secret="private"),
        transport=httpx.MockTransport(lambda _: httpx.Response(503)),
    )
    with pytest.raises(IdentityUnavailable):
        adapter.for_user("alice")
    adapter.close()


def test_unconfigured_membership_does_not_accept_a_claimed_user():
    adapter = KeycloakOrganisations(settings())
    with pytest.raises(IdentityUnavailable):
        adapter.for_user("alice")
    adapter.close()


@pytest.mark.parametrize(
    "origins",
    [
        [],
        ["https://good.example/path"],
        ["http://public.example"],
        ["https://user:secret@example.org"],
        ["http://127.0.0.1:4199", "https://ontoreview.org"],
        ["https://ontoreview.org", "https://ontoreview.org"],
    ],
)
def test_origin_configuration_rejects_unsafe_values(origins):
    with pytest.raises(ValueError):
        settings(public_origins=origins)
