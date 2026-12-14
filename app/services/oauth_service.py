import base64
import ipaddress
import json
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx

from app.core.config import settings
from app.core.exceptions import UnauthorizedException, ValidationException
from app.core.security import (
    create_oauth_exchange_code,
    create_oauth_state_token,
    decode_oauth_exchange_code,
    decode_oauth_state_token,
)
from app.schemas.oauth import OAuthAuthorizeResponse, OAuthProviderId, OAuthProviderInfo
from app.schemas.user import TokenResponse, TypeProfil
from app.services.auth_service import AuthService

_CONSUMED_EXCHANGE_JTIS: dict[str, float] = {}
_EXCHANGE_JTI_TTL_SECONDS = 120.0


@dataclass(frozen=True)
class OAuthProviderSpec:
    id: OAuthProviderId
    label: str
    authorize_endpoint: str
    exchange_endpoint: str
    userinfo_endpoint: str
    scope: str
    required_env_vars: tuple[str, str]
    availability_note: str | None = None
    extra_authorize_params: tuple[tuple[str, str], ...] = ()


def _get_provider_specs() -> dict[OAuthProviderId, OAuthProviderSpec]:
    return {
        OAuthProviderId.GOOGLE: OAuthProviderSpec(
            id=OAuthProviderId.GOOGLE,
            label="Google",
            authorize_endpoint="https://accounts.google.com/o/oauth2/v2/auth",
            exchange_endpoint="https://oauth2.googleapis.com/token",
            userinfo_endpoint="https://openidconnect.googleapis.com/v1/userinfo",
            scope="openid email profile",
            required_env_vars=("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"),
            extra_authorize_params=(("prompt", "select_account"),),
        ),
        OAuthProviderId.INDEED: OAuthProviderSpec(
            id=OAuthProviderId.INDEED,
            label="Indeed",
            authorize_endpoint="https://secure.indeed.com/oauth/v2/authorize",
            exchange_endpoint="https://apis.indeed.com/oauth/v2/tokens",
            userinfo_endpoint="https://secure.indeed.com/v2/api/userinfo",
            scope="email offline_access",
            required_env_vars=("INDEED_CLIENT_ID", "INDEED_CLIENT_SECRET"),
            availability_note="Requiert une application partenaire approuvée par Indeed Developer.",
        ),
        OAuthProviderId.FRANCE_IDENTITE: OAuthProviderSpec(
            id=OAuthProviderId.FRANCE_IDENTITE,
            label="France Identité",
            authorize_endpoint=settings.FRANCE_IDENTITE_AUTHORIZE_URL,
            exchange_endpoint=settings.FRANCE_IDENTITE_TOKEN_URL,
            userinfo_endpoint=settings.FRANCE_IDENTITE_USERINFO_URL,
            scope="openid given_name family_name email",
            required_env_vars=("FRANCE_IDENTITE_CLIENT_ID", "FRANCE_IDENTITE_CLIENT_SECRET"),
            availability_note="Requiert une habilitation FranceConnect / FranceConnect+ (DINUM).",
            extra_authorize_params=(("acr_values", settings.FRANCE_IDENTITE_ACR_VALUES),),
        ),
        OAuthProviderId.LINKEDIN: OAuthProviderSpec(
            id=OAuthProviderId.LINKEDIN,
            label="LinkedIn",
            authorize_endpoint="https://www.linkedin.com/oauth/v2/authorization",
            exchange_endpoint="https://www.linkedin.com/oauth/v2/accessToken",
            userinfo_endpoint="https://api.linkedin.com/v2/userinfo",
            scope="openid profile email",
            required_env_vars=("LINKEDIN_CLIENT_ID", "LINKEDIN_CLIENT_SECRET"),
        ),
    }


def _is_private_lan_host(hostname: str | None) -> bool:
    if not hostname:
        return False
    if hostname in {"localhost", "127.0.0.1"}:
        return True
    try:
        ip = ipaddress.ip_address(hostname)
    except ValueError:
        return False
    return ip.is_private and not ip.is_unspecified


def validate_frontend_origin(origin: str) -> str:
    """Validate that frontend_origin belongs to CORS_ORIGINS, localhost, or a LAN RFC1918 IP."""
    cleaned = origin.strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValidationException("Invalid frontend_origin")
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise ValidationException("Invalid frontend_origin")

    normalized = f"{parsed.scheme}://{parsed.netloc}"
    cors_list = (
        [settings.CORS_ORIGINS]
        if isinstance(settings.CORS_ORIGINS, str)
        else list(settings.CORS_ORIGINS)
    )
    allowed_origins = {item.strip().rstrip("/") for item in cors_list if item.strip()}
    if normalized in allowed_origins or _is_private_lan_host(parsed.hostname):
        return normalized
    raise ValidationException("frontend_origin is not allowed")


def _extract_userinfo_claims(response: httpx.Response) -> dict[str, Any]:
    """Parse JSON or JWT-formatted OIDC userinfo payloads (e.g. FranceConnect v2)."""
    content_type = response.headers.get("content-type", "").lower()
    body_text = response.text.strip()
    if "application/jwt" in content_type or (
        body_text.count(".") == 2 and not body_text.startswith("{")
    ):
        parts = body_text.split(".")
        if len(parts) != 3:
            raise UnauthorizedException("Invalid JWT userinfo payload from OAuth provider")
        segment = parts[1]
        padding = "=" * (-len(segment) % 4)
        decoded = base64.urlsafe_b64decode((segment + padding).encode("ascii"))
        parsed = json.loads(decoded.decode("utf-8"))
        if isinstance(parsed, dict):
            return parsed
        raise UnauthorizedException("Invalid userinfo claims from OAuth provider")

    parsed = response.json()
    if not isinstance(parsed, dict):
        raise UnauthorizedException("Invalid userinfo response from OAuth provider")
    return parsed


def _prune_consumed_jtis(now_ts: float) -> None:
    expired = [k for k, exp_ts in _CONSUMED_EXCHANGE_JTIS.items() if exp_ts <= now_ts]
    for k in expired:
        _CONSUMED_EXCHANGE_JTIS.pop(k, None)


class OAuthService:
    """Orchestrates OAuth 2.0 / OIDC login & registration across configured providers."""

    def __init__(self, auth_service: AuthService) -> None:
        self._auth_service = auth_service

    @staticmethod
    def _credentials_for(spec: OAuthProviderSpec) -> tuple[str, str]:
        client_id_key, client_secret_key = spec.required_env_vars
        client_id = str(getattr(settings, client_id_key, "") or "").strip()
        client_secret = str(getattr(settings, client_secret_key, "") or "").strip()
        return client_id, client_secret

    def list_providers(self) -> list[OAuthProviderInfo]:
        specs = _get_provider_specs()
        result: list[OAuthProviderInfo] = []
        for provider_id in (
            OAuthProviderId.GOOGLE,
            OAuthProviderId.INDEED,
            OAuthProviderId.FRANCE_IDENTITE,
            OAuthProviderId.LINKEDIN,
        ):
            spec = specs[provider_id]
            client_id, client_secret = self._credentials_for(spec)
            result.append(
                OAuthProviderInfo(
                    id=spec.id,
                    label=spec.label,
                    configured=bool(client_id and client_secret),
                    required_env_vars=list(spec.required_env_vars),
                    availability_note=spec.availability_note,
                )
            )
        return result

    def build_authorization_url(
        self,
        provider: OAuthProviderId,
        *,
        mode: str = "login",
        type_profil: TypeProfil = TypeProfil.USAGER,
        frontend_origin: str,
    ) -> OAuthAuthorizeResponse:
        if mode not in {"login", "register"}:
            raise ValidationException("OAuth mode must be 'login' or 'register'")
        if type_profil != TypeProfil.USAGER:
            raise ValidationException(
                "L'inscription publique crée uniquement un compte usager. "
                "Faites une demande depuis votre profil pour devenir chauffeur ou partenaire."
            )

        validated_origin = validate_frontend_origin(frontend_origin)
        specs = _get_provider_specs()
        spec = specs[provider]
        client_id, client_secret = self._credentials_for(spec)
        if not client_id or not client_secret:
            env_list = ", ".join(spec.required_env_vars)
            raise ValidationException(
                f"Le fournisseur {spec.label} n'est pas encore configuré "
                f"sur le serveur ({env_list})."
            )

        redirect_base = settings.OAUTH_REDIRECT_BASE_URL.strip().rstrip("/") or validated_origin
        callback_url = f"{redirect_base}{settings.API_V1_STR}/auth/oauth/{provider.value}/callback"
        nonce = secrets.token_urlsafe(16)
        state = create_oauth_state_token(
            provider=provider.value,
            mode=mode,
            type_profil=type_profil.value,
            frontend_origin=validated_origin,
            callback_url=callback_url,
            nonce=nonce,
        )

        params: dict[str, str] = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": callback_url,
            "scope": spec.scope,
            "state": state,
        }
        if provider == OAuthProviderId.FRANCE_IDENTITE:
            params["nonce"] = nonce
        for key, val in spec.extra_authorize_params:
            if val:
                params[key] = val

        return OAuthAuthorizeResponse(
            provider=provider,
            authorization_url=f"{spec.authorize_endpoint}?{urlencode(params)}",
        )

    async def handle_callback(
        self,
        provider: OAuthProviderId,
        *,
        state: str,
        code: str | None = None,
        error: str | None = None,
        error_description: str | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> str:
        state_payload = decode_oauth_state_token(state)
        if state_payload.get("provider") != provider.value:
            raise UnauthorizedException("OAuth state provider mismatch")

        frontend_origin = str(state_payload["frontend_origin"])
        callback_url = str(state_payload["callback_url"])
        type_profil_raw = str(state_payload.get("type_profil", TypeProfil.USAGER.value))
        try:
            type_profil = TypeProfil(type_profil_raw)
        except ValueError:
            type_profil = TypeProfil.USAGER

        if error or not code:
            err_msg = error_description or error or "Autorisation refusée par le fournisseur"
            query = urlencode({"oauth_error": err_msg, "oauth_provider": provider.value})
            return f"{frontend_origin}/?{query}"

        spec = _get_provider_specs()[provider]
        client_id, client_secret = self._credentials_for(spec)
        if not client_id or not client_secret:
            query = urlencode(
                {
                    "oauth_error": f"{spec.label} non configuré",
                    "oauth_provider": provider.value,
                }
            )
            return f"{frontend_origin}/?{query}"

        claims = await self._fetch_provider_claims(
            spec=spec,
            client_id=client_id,
            client_secret=client_secret,
            code=code,
            callback_url=callback_url,
            http_client=http_client,
        )

        email = str(claims.get("email") or "").strip().lower()
        if not email or "@" not in email:
            query = urlencode(
                {
                    "oauth_error": f"Adresse email non fournie par {spec.label}",
                    "oauth_provider": provider.value,
                }
            )
            return f"{frontend_origin}/?{query}"

        prenom, nom = self._extract_names(claims, email)
        user_record = await self._auth_service.authenticate_or_register_oauth_user(
            email=email,
            prenom=prenom,
            nom=nom,
            type_profil=type_profil,
        )
        exchange_code = create_oauth_exchange_code(
            user_id=user_record.id_utilisateur,
            provider=provider.value,
        )
        query = urlencode({"oauth_code": exchange_code, "oauth_provider": provider.value})
        return f"{frontend_origin}/?{query}"

    @staticmethod
    def _extract_names(claims: dict[str, Any], email: str) -> tuple[str, str]:
        prenom = str(claims.get("given_name") or "").strip()
        nom = str(claims.get("family_name") or "").strip()
        if not prenom and not nom:
            full_name = str(claims.get("name") or "").strip()
            if full_name:
                parts = full_name.split(None, 1)
                prenom = parts[0]
                nom = parts[1] if len(parts) > 1 else "Ingeco"
        if not prenom:
            prenom = email.split("@", 1)[0] or "Ingeco"
        if not nom:
            nom = "Utilisateur"
        return prenom, nom

    async def _fetch_provider_claims(
        self,
        *,
        spec: OAuthProviderSpec,
        client_id: str,
        client_secret: str,
        code: str,
        callback_url: str,
        http_client: httpx.AsyncClient | None = None,
    ) -> dict[str, Any]:
        owns_client = http_client is None
        client = http_client or httpx.AsyncClient(timeout=10.0)
        try:
            token_resp = await client.post(
                spec.exchange_endpoint,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": callback_url,
                    "client_id": client_id,
                    "client_secret": client_secret,
                },
                headers={"Accept": "application/json"},
            )
            if token_resp.status_code >= 400:
                raise UnauthorizedException(f"OAuth token exchange failed for {spec.label}")
            token_json = token_resp.json()
            access_token = str(token_json.get("access_token") or "").strip()
            if not access_token:
                raise UnauthorizedException(f"Missing access token from {spec.label}")

            userinfo_resp = await client.get(
                spec.userinfo_endpoint,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json, application/jwt",
                },
            )
            if userinfo_resp.status_code >= 400:
                raise UnauthorizedException(f"OAuth userinfo fetch failed for {spec.label}")
            return _extract_userinfo_claims(userinfo_resp)
        finally:
            if owns_client:
                await client.aclose()

    async def exchange_code(self, code: str) -> TokenResponse:
        payload = decode_oauth_exchange_code(code)
        jti = str(payload["jti"])
        now_ts = time.time()
        _prune_consumed_jtis(now_ts)
        if jti in _CONSUMED_EXCHANGE_JTIS:
            raise UnauthorizedException("OAuth exchange code already used")
        _CONSUMED_EXCHANGE_JTIS[jti] = now_ts + _EXCHANGE_JTI_TTL_SECONDS

        try:
            user_id = int(payload["sub"])
        except (KeyError, TypeError, ValueError) as exc:
            raise UnauthorizedException("Invalid OAuth exchange code subject") from exc
        return await self._auth_service.issue_token_for_user_id(user_id)
