from abc import ABC, abstractmethod
from datetime import date
from typing import Any

from app.schemas.user import TypeProfil, UserRecord, UserRegister, UserUpdate

_UPDATABLE_USER_FIELDS = (
    "centres_interet",
    "commune_residence",
    "date_naissance",
    "nom",
    "prenom",
    "statut",
    "telephone",
)


def build_user_record(
    *,
    user_id: int,
    user_in: UserRegister,
    password_hash: str,
    created_date: date,
) -> UserRecord:
    """Build a persisted UserRecord from a registration payload."""
    return UserRecord(
        id_utilisateur=user_id,
        nom=user_in.nom,
        prenom=user_in.prenom,
        email=user_in.email,
        telephone=user_in.telephone,
        date_naissance=user_in.date_naissance,
        commune_residence=user_in.commune_residence,
        statut=user_in.statut,
        centres_interet=user_in.centres_interet,
        type_profil=user_in.type_profil,
        date_creation=created_date,
        usager_profile=user_in.usager_profile,
        chauffeur_profile=user_in.chauffeur_profile,
        mot_de_passe_hash=password_hash,
    )


def merge_user_update(existing: UserRecord, user_in: UserUpdate) -> UserRecord:
    """Return an updated UserRecord by applying explicitly set fields from UserUpdate."""
    updates: dict[str, Any] = {
        field: getattr(user_in, field)
        for field in _UPDATABLE_USER_FIELDS
        if field in user_in.model_fields_set
    }
    if user_in.usager_profile is not None and existing.type_profil == TypeProfil.USAGER:
        updates["usager_profile"] = user_in.usager_profile
    if user_in.chauffeur_profile is not None and existing.type_profil == TypeProfil.CHAUFFEUR:
        updates["chauffeur_profile"] = user_in.chauffeur_profile
    return existing.model_copy(update=updates)


class IUserRepository(ABC):
    """Outbound port for user account persistence."""

    @abstractmethod
    async def get_by_id(self, user_id: int) -> UserRecord | None:
        """Return a stored user record by ID, or None if missing."""

    @abstractmethod
    async def get_by_email(self, email: str) -> UserRecord | None:
        """Return a stored user record by normalized email, or None if missing."""

    @abstractmethod
    async def create(self, user_in: UserRegister, password_hash: str) -> UserRecord:
        """Persist a new user account and any specialization profile."""

    @abstractmethod
    async def update(self, user_id: int, user_in: UserUpdate) -> UserRecord | None:
        """Apply partial profile updates to an existing user account."""

    @abstractmethod
    async def update_password(self, user_id: int, password_hash: str) -> bool:
        """Replace the stored password hash for the specified user ID."""

    @abstractmethod
    async def set_role_by_email(self, email: str, role: TypeProfil) -> UserRecord | None:
        """Assign a new profile role to the account matching the email, if present."""

    @abstractmethod
    async def delete(self, user_id: int) -> bool:
        """Delete a user account by ID and return whether a row was removed."""


# Alias for clean architecture conventions
UserRepository = IUserRepository
