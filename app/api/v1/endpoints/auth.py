from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import RedirectResponse

from app.api.deps import get_auth_service, get_current_user, get_oauth_service
from app.core.exceptions import ValidationException
from app.core.responses import APIResponse
from app.repositories.demarche_repository import IDemarcheRepository
from app.repositories.favori_repository import IFavoriRepository
from app.repositories.memory_demarche_repository import get_demarche_repository
from app.repositories.memory_favori_repository import get_favori_repository
from app.repositories.memory_mobilite_catalog_repository import get_mobilite_catalog_repository
from app.repositories.mobilite_catalog_repository import IMobiliteCatalogRepository
from app.repositories.role_request_repository import (
    IRoleRequestRepository,
    get_role_request_repository,
)
from app.schemas.oauth import (
    OAuthAuthorizeResponse,
    OAuthExchangeRequest,
    OAuthProviderId,
    OAuthProviderInfo,
)
from app.schemas.user import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    ResetPasswordRequest,
    TokenResponse,
    TypeProfil,
    UserDataExport,
    UserLogin,
    UserRead,
    UserRegister,
    UserUpdate,
)
from app.services.auth_service import AuthService
from app.services.oauth_service import OAuthService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=APIResponse[UserRead],
    status_code=status.HTTP_201_CREATED,
)
async def register(
    user_in: UserRegister,
    service: AuthService = Depends(get_auth_service),
) -> APIResponse[UserRead]:
    """Register a new user account (public registration strictly creates usager accounts)."""
    if user_in.type_profil != TypeProfil.USAGER:
        raise ValidationException(
            "L'inscription publique crée uniquement un compte usager. "
            "Faites une demande depuis votre profil pour devenir chauffeur ou partenaire."
        )
    user = await service.register_user(user_in)
    return APIResponse(data=user, message="User registered successfully")


@router.post(
    "/login",
    response_model=APIResponse[TokenResponse],
    status_code=status.HTTP_200_OK,
)
async def login(
    credentials: UserLogin,
    service: AuthService = Depends(get_auth_service),
) -> APIResponse[TokenResponse]:
    """Authenticate a user and return a JWT access token."""
    token_data = await service.authenticate_user(credentials)
    return APIResponse(data=token_data, message="Login successful")


@router.get(
    "/me",
    response_model=APIResponse[UserRead],
    status_code=status.HTTP_200_OK,
)
async def get_me(
    current_user: UserRead = Depends(get_current_user),
) -> APIResponse[UserRead]:
    """Retrieve the authenticated user's profile."""
    return APIResponse(data=current_user, message="User profile retrieved successfully")


@router.patch(
    "/me",
    response_model=APIResponse[UserRead],
    status_code=status.HTTP_200_OK,
)
async def update_me(
    user_in: UserUpdate,
    current_user: UserRead = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
) -> APIResponse[UserRead]:
    """Partially update the authenticated user's profile."""
    updated = await service.update_profile(current_user.id_utilisateur, user_in)
    return APIResponse(data=updated, message="User profile updated successfully")


@router.delete(
    "/me",
    response_model=APIResponse[None],
    status_code=status.HTTP_200_OK,
)
async def delete_me(
    current_user: UserRead = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
) -> APIResponse[None]:
    """Delete the authenticated user's account (RGPD right to erasure)."""
    await service.delete_account(current_user.id_utilisateur)
    return APIResponse(data=None, message="User account deleted successfully")


@router.get(
    "/me/export",
    response_model=APIResponse[UserDataExport],
    status_code=status.HTTP_200_OK,
)
async def export_me(
    current_user: UserRead = Depends(get_current_user),
    demarche_repo: IDemarcheRepository = Depends(get_demarche_repository),
    favori_repo: IFavoriRepository = Depends(get_favori_repository),
    role_request_repo: IRoleRequestRepository = Depends(get_role_request_repository),
    catalog_repo: IMobiliteCatalogRepository = Depends(get_mobilite_catalog_repository),
) -> APIResponse[UserDataExport]:
    """Export all personal data held for the authenticated user (RGPD Art. 15 & 20)."""
    demarches = await demarche_repo.list_by_user(current_user.id_utilisateur)
    favoris = await favori_repo.list_by_user(current_user.id_utilisateur)
    role_requests = await role_request_repo.list_by_user(current_user.id_utilisateur)
    proposed_points = await catalog_repo.list_points_by_user(current_user.id_utilisateur)
    export_payload = UserDataExport(
        exported_at=datetime.now(UTC),
        legal_basis_notice=(
            "Export généré au titre des articles 15 (accès) et 20 (portabilité) du RGPD. "
            "Traitements fondés sur l'exécution du service territorial (Art. 6.1.b) et votre "
            "consentement explicite pour la géolocalisation et le suivi en direct (Art. 6.1.a)."
        ),
        profile=current_user,
        demarches=[d.model_dump(mode="json") for d in demarches],
        favoris=[f.model_dump(mode="json") for f in favoris],
        role_requests=[r.model_dump(mode="json") for r in role_requests],
        points_proposes=[p.model_dump(mode="json") for p in proposed_points],
        live_tracking_policy=(
            "Les coordonnées GPS en direct des chauffeurs sont exclusivement conservées en "
            "mémoire vive (TTL maximal de 15 minutes), purgées dès l'arrivée, l'annulation "
            "ou le retrait du consentement, sans aucun archivage d'historique."
        ),
    )
    return APIResponse(data=export_payload, message="RGPD data export generated successfully")


@router.post(
    "/change-password",
    response_model=APIResponse[None],
    status_code=status.HTTP_200_OK,
)
async def change_password(
    payload: ChangePasswordRequest,
    current_user: UserRead = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
) -> APIResponse[None]:
    """Change the authenticated user's password after verifying the current one."""
    await service.change_password(current_user.id_utilisateur, payload)
    return APIResponse(data=None, message="Password updated successfully")


@router.post(
    "/forgot-password",
    response_model=APIResponse[ForgotPasswordResponse],
    status_code=status.HTTP_200_OK,
)
async def forgot_password(
    payload: ForgotPasswordRequest,
    service: AuthService = Depends(get_auth_service),
) -> APIResponse[ForgotPasswordResponse]:
    """Generate a prototype password-reset token without leaking account existence."""
    result = await service.request_password_reset(payload.email)
    return APIResponse(data=result, message=result.message)


@router.post(
    "/reset-password",
    response_model=APIResponse[None],
    status_code=status.HTTP_200_OK,
)
async def reset_password(
    payload: ResetPasswordRequest,
    service: AuthService = Depends(get_auth_service),
) -> APIResponse[None]:
    """Reset a user's password using a valid password-reset token."""
    await service.reset_password(payload)
    return APIResponse(data=None, message="Password reset successfully")


@router.get(
    "/oauth/providers",
    response_model=APIResponse[list[OAuthProviderInfo]],
    status_code=status.HTTP_200_OK,
)
async def list_oauth_providers(
    service: OAuthService = Depends(get_oauth_service),
) -> APIResponse[list[OAuthProviderInfo]]:
    """List supported OAuth 2.0 / OIDC providers and their configuration status."""
    providers = service.list_providers()
    return APIResponse(data=providers, message="OAuth providers retrieved successfully")


@router.get(
    "/oauth/{provider}/authorize",
    response_model=APIResponse[OAuthAuthorizeResponse],
    status_code=status.HTTP_200_OK,
)
async def oauth_authorize(
    provider: OAuthProviderId,
    frontend_origin: Annotated[str, Query(min_length=7, max_length=255)],
    mode: Annotated[str, Query()] = "login",
    type_profil: Annotated[TypeProfil, Query()] = TypeProfil.USAGER,
    service: OAuthService = Depends(get_oauth_service),
) -> APIResponse[OAuthAuthorizeResponse]:
    """Generate a signed OAuth authorization URL for the chosen provider."""
    data = service.build_authorization_url(
        provider,
        mode=mode,
        type_profil=type_profil,
        frontend_origin=frontend_origin,
    )
    return APIResponse(data=data, message="OAuth authorization URL generated")


@router.get(
    "/oauth/{provider}/callback",
    status_code=status.HTTP_302_FOUND,
)
async def oauth_callback(
    provider: OAuthProviderId,
    state: Annotated[str, Query(min_length=10)],
    code: Annotated[str | None, Query()] = None,
    error: Annotated[str | None, Query()] = None,
    error_description: Annotated[str | None, Query()] = None,
    service: OAuthService = Depends(get_oauth_service),
) -> RedirectResponse:
    """Handle OAuth callback, authenticate/register the user, and redirect with exchange code."""
    redirect_url = await service.handle_callback(
        provider,
        state=state,
        code=code,
        error=error,
        error_description=error_description,
    )
    return RedirectResponse(url=redirect_url, status_code=status.HTTP_302_FOUND)


@router.post(
    "/oauth/exchange",
    response_model=APIResponse[TokenResponse],
    status_code=status.HTTP_200_OK,
)
async def oauth_exchange(
    payload: OAuthExchangeRequest,
    service: OAuthService = Depends(get_oauth_service),
) -> APIResponse[TokenResponse]:
    """Exchange a one-time OAuth code for a platform JWT access token."""
    token_data = await service.exchange_code(payload.code)
    return APIResponse(data=token_data, message="OAuth login successful")
