from app.core.config import settings
from app.core.exceptions import ConflictException, UnauthorizedException
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.repositories.user_repository import IUserRepository
from app.schemas.user import TokenResponse, UserLogin, UserRead, UserRegister

_TIMING_GUARD_DIGEST = f"pbkdf2_sha256$600000${'00' * 16}${'00' * 32}"


class AuthService:
    """Application use cases for user registration, login, and identity resolution."""

    def __init__(self, repository: IUserRepository) -> None:
        self._repo = repository

    async def register_user(self, user_in: UserRegister) -> UserRead:
        existing = await self._repo.get_by_email(user_in.email)
        if existing is not None:
            raise ConflictException("Email already registered")

        password_hash = hash_password(user_in.mot_de_passe)
        record = await self._repo.create(user_in, password_hash)
        return record.to_read()

    async def authenticate_user(self, credentials: UserLogin) -> TokenResponse:
        record = await self._repo.get_by_email(credentials.email)
        if record is None:
            verify_password(credentials.mot_de_passe, _TIMING_GUARD_DIGEST)
            raise UnauthorizedException("Invalid email or password")

        if not verify_password(credentials.mot_de_passe, record.mot_de_passe_hash):
            raise UnauthorizedException("Invalid email or password")

        token = create_access_token(
            subject=record.id_utilisateur,
            extra_claims={
                "email": record.email,
                "type_profil": record.type_profil.value,
            },
        )
        return TokenResponse(
            access_token=token,
            expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            user=record.to_read(),
        )

    async def get_current_user(self, token: str) -> UserRead:
        payload = decode_access_token(token)
        try:
            user_id = int(payload["sub"])
        except (KeyError, TypeError, ValueError) as exc:
            raise UnauthorizedException("Invalid or expired authentication token") from exc

        record = await self._repo.get_by_id(user_id)
        if record is None:
            raise UnauthorizedException("User not found")
        return record.to_read()
