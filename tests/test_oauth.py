import base64
import json
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.core.config import settings
from app.core.exceptions import UnauthorizedException, ValidationException
from app.repositories.memory_demarche_repository import (
    InMemoryDemarcheRepository,
    get_demarche_repository,
)
from app.repositories.memory_favori_repository import (
    InMemoryFavoriRepository,
    get_favori_repository,
)
from app.repositories.memory_user_repository import InMemoryUserRepository, get_user_repository
from app.schemas.oauth import OAuthProviderId
from app.schemas.user import TypeProfil
from app.services.auth_service import AuthService
from app.services.oauth_service import OAuthService
from tests.helpers import overridden_client


def _make_services() -> tuple[InMemoryUserRepository, AuthService, OAuthService]:
    repo = InMemoryUserRepository()
    auth_service = AuthService(
        repository=repo,
        favori_repo=InMemoryFavoriRepository(),
        demarche_repo=InMemoryDemarcheRepository(),
    )
    return repo, auth_service, OAuthService(auth_service=auth_service)


@pytest.mark.asyncio
async def test_list_oauth_providers_via_http(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "g-client")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", "g-secret")
    monkeypatch.setattr(settings, "INDEED_CLIENT_ID", "")
    monkeypatch.setattr(settings, "INDEED_CLIENT_SECRET", "")
    monkeypatch.setattr(settings, "FRANCE_IDENTITE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "FRANCE_IDENTITE_CLIENT_SECRET", "")
    monkeypatch.setattr(settings, "LINKEDIN_CLIENT_ID", "li-client")
    monkeypatch.setattr(settings, "LINKEDIN_CLIENT_SECRET", "li-secret")

    user_repo = InMemoryUserRepository()
    async with overridden_client(
        {
            get_user_repository: lambda: user_repo,
            get_favori_repository: InMemoryFavoriRepository,
            get_demarche_repository: InMemoryDemarcheRepository,
        }
    ) as client:
        resp = await client.get("/api/v1/auth/oauth/providers")

    assert resp.status_code == 200
    items = resp.json()["data"]
    assert [item["id"] for item in items] == [
        "google",
        "indeed",
        "france_identite",
        "linkedin",
    ]
    by_id = {item["id"]: item for item in items}
    assert by_id["google"]["configured"] is True
    assert by_id["linkedin"]["configured"] is True
    assert by_id["indeed"]["configured"] is False
    assert by_id["france_identite"]["configured"] is False


@pytest.mark.asyncio
async def test_authorize_endpoints_validation_and_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", "")
    monkeypatch.setattr(settings, "FRANCE_IDENTITE_CLIENT_ID", "fi-client")
    monkeypatch.setattr(settings, "FRANCE_IDENTITE_CLIENT_SECRET", "fi-secret")
    monkeypatch.setattr(settings, "INDEED_CLIENT_ID", "in-client")
    monkeypatch.setattr(settings, "INDEED_CLIENT_SECRET", "in-secret")

    user_repo = InMemoryUserRepository()
    async with overridden_client(
        {
            get_user_repository: lambda: user_repo,
            get_favori_repository: InMemoryFavoriRepository,
            get_demarche_repository: InMemoryDemarcheRepository,
        }
    ) as client:
        unconf = await client.get(
            "/api/v1/auth/oauth/google/authorize",
            params={"frontend_origin": "http://localhost:5173"},
        )
        assert unconf.status_code == 422

        bad_origin = await client.get(
            "/api/v1/auth/oauth/france_identite/authorize",
            params={"frontend_origin": "https://evil.example.com"},
        )
        assert bad_origin.status_code == 422

        admin_role = await client.get(
            "/api/v1/auth/oauth/france_identite/authorize",
            params={
                "frontend_origin": "http://localhost:5173",
                "mode": "register",
                "type_profil": "admin",
            },
        )
        assert admin_role.status_code == 422

        partenaire_role = await client.get(
            "/api/v1/auth/oauth/france_identite/authorize",
            params={
                "frontend_origin": "http://localhost:5173",
                "mode": "register",
                "type_profil": "partenaire",
            },
        )
        assert partenaire_role.status_code == 422

        fi_resp = await client.get(
            "/api/v1/auth/oauth/france_identite/authorize",
            params={
                "frontend_origin": "https://192.168.1.88:5173",
                "mode": "register",
                "type_profil": "usager",
            },
        )
        assert fi_resp.status_code == 200
        fi_url = urlparse(fi_resp.json()["data"]["authorization_url"])
        fi_qs = parse_qs(fi_url.query)
        assert fi_qs["client_id"] == ["fi-client"]
        assert fi_qs["acr_values"] == ["eidas2"]
        assert "nonce" in fi_qs
        assert fi_qs["redirect_uri"] == [
            "https://192.168.1.88:5173/api/v1/auth/oauth/france_identite/callback"
        ]

        indeed_resp = await client.get(
            "/api/v1/auth/oauth/indeed/authorize",
            params={"frontend_origin": "http://localhost:5173"},
        )
        assert indeed_resp.status_code == 200
        indeed_auth_url = indeed_resp.json()["data"]["authorization_url"]
        assert "secure.indeed.com/oauth/v2/authorize" in indeed_auth_url


@pytest.mark.asyncio
async def test_oauth_callback_registers_logs_in_and_prevents_replay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "g-client")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", "g-secret")
    monkeypatch.setattr(settings, "FRANCE_IDENTITE_CLIENT_ID", "fi-client")
    monkeypatch.setattr(settings, "FRANCE_IDENTITE_CLIENT_SECRET", "fi-secret")

    _, _, oauth = _make_services()

    auth_resp = oauth.build_authorization_url(
        OAuthProviderId.GOOGLE,
        mode="register",
        type_profil=TypeProfil.USAGER,
        frontend_origin="http://localhost:5173",
    )
    state = parse_qs(urlparse(auth_resp.authorization_url).query)["state"][0]

    def handler(request: httpx.Request) -> httpx.Response:
        if "oauth2.googleapis.com/token" in str(request.url):
            return httpx.Response(200, json={"access_token": "provider-token"})
        return httpx.Response(
            200,
            json={
                "email": "amina.oauth@example.com",
                "given_name": "Amina",
                "family_name": "Diallo",
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as stub_client:
        redirect_url = await oauth.handle_callback(
            OAuthProviderId.GOOGLE,
            state=state,
            code="auth-code-123",
            http_client=stub_client,
        )

    qs = parse_qs(urlparse(redirect_url).query)
    assert redirect_url.startswith("http://localhost:5173/?")
    assert qs["oauth_provider"] == ["google"]
    exchange_code = qs["oauth_code"][0]

    token_resp = await oauth.exchange_code(exchange_code)
    assert token_resp.user.email == "amina.oauth@example.com"
    assert token_resp.user.type_profil == TypeProfil.USAGER

    # Single-use exchange code must reject replay
    with pytest.raises(UnauthorizedException):
        await oauth.exchange_code(exchange_code)

    # Existing user signing in via France Identité JWT userinfo reuses account
    fi_auth = oauth.build_authorization_url(
        OAuthProviderId.FRANCE_IDENTITE,
        mode="login",
        type_profil=TypeProfil.USAGER,
        frontend_origin="http://localhost:5173",
    )
    fi_state = parse_qs(urlparse(fi_auth.authorization_url).query)["state"][0]
    jwt_payload = base64.urlsafe_b64encode(
        json.dumps(
            {
                "email": "amina.oauth@example.com",
                "given_name": "Amina",
                "family_name": "Diallo",
            }
        ).encode("utf-8")
    ).rstrip(b"=").decode("ascii")

    def fi_handler(request: httpx.Request) -> httpx.Response:
        if "token" in str(request.url):
            return httpx.Response(200, json={"access_token": "fi-access"})
        return httpx.Response(
            200,
            text=f"eyJhbGciOiJub25lIn0.{jwt_payload}.sig",
            headers={"content-type": "application/jwt"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(fi_handler)) as fi_client:
        fi_redirect = await oauth.handle_callback(
            OAuthProviderId.FRANCE_IDENTITE,
            state=fi_state,
            code="fi-code",
            http_client=fi_client,
        )
    fi_exchange = parse_qs(urlparse(fi_redirect).query)["oauth_code"][0]
    fi_token = await oauth.exchange_code(fi_exchange)
    assert fi_token.user.id_utilisateur == token_resp.user.id_utilisateur


@pytest.mark.asyncio
async def test_oauth_callback_provider_error_and_exchange_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "LINKEDIN_CLIENT_ID", "li-id")
    monkeypatch.setattr(settings, "LINKEDIN_CLIENT_SECRET", "li-sec")

    user_repo = InMemoryUserRepository()
    async with overridden_client(
        {
            get_user_repository: lambda: user_repo,
            get_favori_repository: InMemoryFavoriRepository,
            get_demarche_repository: InMemoryDemarcheRepository,
        }
    ) as client:
        auth = await client.get(
            "/api/v1/auth/oauth/linkedin/authorize",
            params={"frontend_origin": "http://localhost:5173"},
        )
        state = parse_qs(urlparse(auth.json()["data"]["authorization_url"]).query)["state"][0]

        err_cb = await client.get(
            "/api/v1/auth/oauth/linkedin/callback",
            params={"state": state, "error": "access_denied"},
            follow_redirects=False,
        )
        assert err_cb.status_code == 302
        location = err_cb.headers["location"]
        assert "oauth_error=access_denied" in location
        assert "oauth_provider=linkedin" in location

        bad_exchange = await client.post(
            "/api/v1/auth/oauth/exchange",
            json={"code": "not-a-valid-exchange-token"},
        )
        assert bad_exchange.status_code == 401
        assert "invalid" in bad_exchange.json()["error"].lower()

    with pytest.raises(ValidationException):
        _, _, oauth = _make_services()
        oauth.build_authorization_url(
            OAuthProviderId.LINKEDIN,
            mode="invalid",
            frontend_origin="http://localhost:5173",
        )
