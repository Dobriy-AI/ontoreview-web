"""Keycloak organisation access. No duplicate membership table or password store."""

import time
from urllib.parse import quote

import httpx


class IdentityUnavailable(Exception):
    pass


class KeycloakOrganisations:
    """Small adapter for the native Organizations API available in Keycloak 26.5.

    Use a separately provisioned service identity. On older Keycloak releases,
    write permissions are broad. Provisioning that identity is an infrastructure
    decision, never an automatic action of the web application.
    """

    def __init__(self, settings, transport=None):
        self.settings = settings
        self.http = httpx.Client(timeout=10, transport=transport)
        self._token = None
        self._expires = 0

    @property
    def configured(self):
        return bool(
            self.settings.issuer
            and self.settings.organisation_client_id
            and self.settings.organisation_client_secret.get_secret_value()
        )

    def close(self):
        self.http.close()

    def _headers(self):
        if not self.configured:
            raise IdentityUnavailable("Organisation integration is not configured")
        if not self._token or time.monotonic() >= self._expires:
            response = self.http.post(
                self.settings.issuer + "/protocol/openid-connect/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.settings.organisation_client_id,
                    "client_secret": self.settings.organisation_client_secret.get_secret_value(),
                },
            )
            response.raise_for_status()
            token = response.json()
            self._token = token["access_token"]
            self._expires = time.monotonic() + max(0, int(token.get("expires_in", 60)) - 15)
        return {"Authorization": "Bearer " + self._token}

    def for_user(self, subject):
        issuer = self.settings.issuer.rstrip("/")
        base, realm = issuer.rsplit("/realms/", 1)
        url = f"{base}/admin/realms/{realm}/organizations/members/{quote(subject, safe='')}/organizations"
        try:
            response = self.http.get(
                url, headers=self._headers(), params={"briefRepresentation": "false"}
            )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, list):
                raise ValueError("Expected organisation list")
            # Membership is fetched on every access, not trusted from a stale token.
            return [
                {"id": str(row["id"]), "name": str(row["name"])}
                for row in data
                if row.get("enabled", True)
            ]
        except (httpx.HTTPError, KeyError, ValueError) as error:
            raise IdentityUnavailable("Organisation membership could not be verified") from error
