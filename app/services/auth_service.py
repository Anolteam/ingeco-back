import hmac
import secrets
from typing import Any

from app.core.config import settings
from app.core.exceptions import (
    ConflictException,
    NotFoundException,
    UnauthorizedException,
    ValidationException,
)
from app.core.security import (
    create_access_token,
    create_password_reset_token,
    decode_access_token,
    decode_password_reset_token,
    hash_password,
    password_hash_fingerprint,
    verify_password,
)
from app.repositories.demarche_repository import IDemarcheRepository
from app.repositories.favori_repository import IFavoriRepository
from app.repositories.user_repository import IUserRepository
from app.schemas.user import (
    ChangePasswordRequest,
    ForgotPasswordResponse,
    ResetPasswordRequest,
    TokenResponse,
    TypeProfil,
    UserLogin,
    UserRead,
    UserRecord,
    UserRegister,
    UserUpdate,
)

_TIMING_GUARD_DIGEST = f"pbkdf2_sha256$600000${'00' * 16}${'00' * 32}"
_RESET_REQUEST_MESSAGE = "If an account exists for this email, a reset token has been generated."


class AuthService:
    """Application use cases for authentication, profile updates, password flows, and erasure."""

    def __init__(
        self,
        repository: IUserRepository,
        favori_repo: IFavoriRepository | None = None,
        demarche_repo: IDemarcheRepository | None = None,
    ) -> None:
        self._repo = repository
        self._favori_repo = favori_repo
        self._demarche_repo = demarche_repo

    @staticmethod
    def _parse_subject_id(payload: dict[str, Any], error_message: str) -> int:
        try:
            return int(payload["sub"])
        except (KeyError, TypeError, ValueError) as exc:
            raise UnauthorizedException(error_message) from exc

    @staticmethod
    def _is_bootstrap_admin(email: str) -> bool:
        if settings.ENVIRONMENT.lower() == "production":
            return False
        raw = settings.BOOTSTRAP_ADMIN_EMAILS
        emails = [raw] if isinstance(raw, str) else list(raw)
        return email.strip().lower() in {item.strip().lower() for item in emails if item.strip()}

    async def _ensure_bootstrap_admin(self, record: UserRecord) -> UserRecord:
        if record.type_profil != TypeProfil.ADMIN and self._is_bootstrap_admin(record.email):
            promoted = await self._repo.set_role_by_email(record.email, TypeProfil.ADMIN)
            if promoted is not None:
                return promoted
        return record

    async def register_user(self, user_in: UserRegister) -> UserRead:
        existing = await self._repo.get_by_email(user_in.email)
        if existing is not None:
            raise ConflictException("Email already registered")

        password_hash = hash_password(user_in.mot_de_passe)
        record = await self._repo.create(user_in, password_hash)
        record = await self._ensure_bootstrap_admin(record)
        return record.to_read()

    async def authenticate_user(self, credentials: UserLogin) -> TokenResponse:
        record = await self._repo.get_by_email(credentials.email)
        if record is None:
            verify_password(credentials.mot_de_passe, _TIMING_GUARD_DIGEST)
            raise UnauthorizedException("Invalid email or password")

        if not verify_password(credentials.mot_de_passe, record.mot_de_passe_hash):
            raise UnauthorizedException("Invalid email or password")

        record = await self._ensure_bootstrap_admin(record)
        return self.issue_token_for_user(record)

    def issue_token_for_user(self, record: UserRecord) -> TokenResponse:
        """Issue an access token response for a resolved UserRecord."""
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

    async def issue_token_for_user_id(self, user_id: int) -> TokenResponse:
        """Look up user by ID and issue a fresh JWT access token."""
        record = await self._repo.get_by_id(user_id)
        if record is None:
            raise UnauthorizedException("User not found")
        record = await self._ensure_bootstrap_admin(record)
        return self.issue_token_for_user(record)

    async def authenticate_or_register_oauth_user(
        self,
        *,
        email: str,
        prenom: str,
        nom: str,
        type_profil: TypeProfil = TypeProfil.USAGER,
    ) -> UserRecord:
        """Return existing user for verified OAuth email or register a new account."""
        if type_profil == TypeProfil.ADMIN:
            raise ValidationException("Admin accounts cannot be created via OAuth registration")

        existing = await self._repo.get_by_email(email)
        if existing is not None:
            return await self._ensure_bootstrap_admin(existing)

        clean_prenom = (prenom or "").strip()[:50] or email.split("@", 1)[0][:50] or "Ingeco"
        clean_nom = (nom or "").strip()[:50] or "Utilisateur"
        random_password = secrets.token_urlsafe(32)
        password_hash = hash_password(random_password)
        user_in = UserRegister(
            nom=clean_nom,
            prenom=clean_prenom,
            email=email,
            mot_de_passe=random_password,
            type_profil=type_profil,
            consentement_rgpd=True,
        )
        record = await self._repo.create(user_in, password_hash)
        return await self._ensure_bootstrap_admin(record)

    async def get_current_user(self, token: str) -> UserRead:
        payload = decode_access_token(token)
        user_id = self._parse_subject_id(payload, "Invalid or expired authentication token")

        record = await self._repo.get_by_id(user_id)
        if record is None:
            raise UnauthorizedException("User not found")
        record = await self._ensure_bootstrap_admin(record)
        return record.to_read()

    async def update_profile(self, user_id: int, user_in: UserUpdate) -> UserRead:
        existing = await self._repo.get_by_id(user_id)
        if existing is None:
            raise NotFoundException("User not found")

        if user_in.usager_profile is not None and existing.type_profil != TypeProfil.USAGER:
            raise ValidationException("usager_profile is only valid when type_profil is 'usager'")
        if user_in.chauffeur_profile is not None and existing.type_profil != TypeProfil.CHAUFFEUR:
            raise ValidationException(
                "chauffeur_profile is only valid when type_profil is 'chauffeur'"
            )

        updated = await self._repo.update(user_id, user_in)
        if updated is None:  # pragma: no cover - defensive guard
            raise NotFoundException("User not found")
        return updated.to_read()

    async def change_password(self, user_id: int, payload: ChangePasswordRequest) -> None:
        record = await self._repo.get_by_id(user_id)
        if record is None:
            raise NotFoundException("User not found")

        if not verify_password(payload.current_password, record.mot_de_passe_hash):
            raise UnauthorizedException("Current password is incorrect")

        updated = await self._repo.update_password(user_id, hash_password(payload.new_password))
        if not updated:  # pragma: no cover - defensive guard
            raise NotFoundException("User not found")

    async def request_password_reset(self, email: str) -> ForgotPasswordResponse:
        record = await self._repo.get_by_email(email)
        reset_token: str | None = None
        if record is not None and settings.ENVIRONMENT.lower() != "production":
            reset_token = create_password_reset_token(
                user_id=record.id_utilisateur,
                email=record.email,
                password_hash=record.mot_de_passe_hash,
            )
        return ForgotPasswordResponse(message=_RESET_REQUEST_MESSAGE, reset_token=reset_token)

    async def reset_password(self, payload: ResetPasswordRequest) -> None:
        invalid_msg = "Invalid or expired password reset token"  # noqa: S105
        token_payload = decode_password_reset_token(payload.token)
        user_id = self._parse_subject_id(token_payload, invalid_msg)

        record = await self._repo.get_by_id(user_id)
        if record is None or record.email != str(token_payload["email"]).strip().lower():
            raise UnauthorizedException(invalid_msg)

        token_fp = str(token_payload.get("pwd_fp", ""))
        expected_fp = password_hash_fingerprint(record.mot_de_passe_hash)
        if not hmac.compare_digest(token_fp, expected_fp):
            raise UnauthorizedException(invalid_msg)

        updated = await self._repo.update_password(user_id, hash_password(payload.new_password))
        if not updated:  # pragma: no cover - defensive guard
            raise UnauthorizedException(invalid_msg)

    async def delete_account(self, user_id: int) -> None:
        deleted = await self._repo.delete(user_id)
        if not deleted:
            raise NotFoundException("User not found")
        if self._favori_repo is not None:
            await self._favori_repo.delete_by_user(user_id)
        if self._demarche_repo is not None:
            await self._demarche_repo.delete_by_user(user_id)
