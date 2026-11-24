from fastapi import APIRouter, Depends, status

from app.api.deps import get_auth_service, get_current_user
from app.core.responses import APIResponse
from app.schemas.user import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    ResetPasswordRequest,
    TokenResponse,
    UserLogin,
    UserRead,
    UserRegister,
    UserUpdate,
)
from app.services.auth_service import AuthService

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
    """Register a new user account."""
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
