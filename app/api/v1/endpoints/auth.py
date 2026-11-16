from fastapi import APIRouter, Depends, status

from app.api.deps import get_auth_service, get_current_user
from app.core.responses import APIResponse
from app.schemas.user import TokenResponse, UserLogin, UserRead, UserRegister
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
