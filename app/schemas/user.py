import re
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def validate_email_format(value: str) -> str:
    """Normalize and validate an email address without external dependencies."""
    normalized = value.strip().lower()
    if len(normalized) > 100 or not _EMAIL_REGEX.match(normalized):
        raise ValueError("Invalid email format")
    return normalized


def _clean_text(value: object, *, empty_as_none: bool) -> object:
    if not isinstance(value, str):
        return value
    stripped = value.strip()
    return None if empty_as_none and not stripped else stripped


def validate_birth_date(value: date | None) -> date | None:
    """Ensure optional birth date falls between 1900-01-01 and today."""
    if value is not None and (value.year < 1900 or value > date.today()):
        raise ValueError("date_naissance must be between 1900-01-01 and today")
    return value


class TypeProfil(StrEnum):
    USAGER = "usager"
    CHAUFFEUR = "chauffeur"
    PARTENAIRE = "partenaire"
    MODERATEUR = "moderateur"
    ADMIN = "admin"


class UsagerProfile(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True)

    statut_prioritaire: bool = False
    besoin_pmr: bool = False


class ChauffeurProfile(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True)

    num_permis: str = Field(..., min_length=1, max_length=50)
    num_carte_vtc: str | None = Field(default=None, max_length=50)
    en_insertion: bool = True
    statut_activite: str = Field(default="actif", max_length=30)


class UserBase(BaseModel):
    nom: str = Field(..., min_length=1, max_length=50)
    prenom: str = Field(..., min_length=1, max_length=50)
    email: str = Field(..., min_length=3, max_length=100)
    telephone: str | None = Field(default=None, max_length=20)
    date_naissance: date | None = None
    commune_residence: str | None = Field(default=None, max_length=100)
    statut: str | None = Field(default="habitant", max_length=50)
    centres_interet: str | None = Field(default=None, max_length=1000)
    type_profil: TypeProfil = TypeProfil.USAGER

    @field_validator("nom", "prenom", mode="before")
    @classmethod
    def strip_required_text(cls, value: object) -> object:
        return _clean_text(value, empty_as_none=False)

    @field_validator("telephone", "commune_residence", "statut", "centres_interet", mode="before")
    @classmethod
    def normalize_optional_text(cls, value: object) -> object:
        return _clean_text(value, empty_as_none=True)

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        return validate_email_format(value)

    @field_validator("date_naissance")
    @classmethod
    def check_birth_date(cls, value: date | None) -> date | None:
        return validate_birth_date(value)


class UserRegister(UserBase):
    mot_de_passe: str = Field(..., min_length=8, max_length=128)
    consentement_rgpd: bool
    usager_profile: UsagerProfile | None = None
    chauffeur_profile: ChauffeurProfile | None = None

    @field_validator("consentement_rgpd")
    @classmethod
    def check_rgpd_consent(cls, value: bool) -> bool:
        if not value:
            raise ValueError("RGPD consent must be explicitly accepted")
        return value

    @field_validator("type_profil")
    @classmethod
    def disallow_admin_registration(cls, value: TypeProfil) -> TypeProfil:
        if value in (TypeProfil.ADMIN, TypeProfil.MODERATEUR):
            raise ValueError(
                "Privileged accounts (admin / moderateur) cannot be created via public registration"
            )
        return value

    @model_validator(mode="after")
    def validate_profile_specialization(self) -> "UserRegister":
        if self.type_profil != TypeProfil.USAGER and self.usager_profile is not None:
            raise ValueError("usager_profile is only valid when type_profil is 'usager'")
        if self.type_profil != TypeProfil.CHAUFFEUR and self.chauffeur_profile is not None:
            raise ValueError("chauffeur_profile is only valid when type_profil is 'chauffeur'")
        if self.type_profil == TypeProfil.USAGER and self.usager_profile is None:
            object.__setattr__(self, "usager_profile", UsagerProfile())
        return self


class UserUpdate(BaseModel):
    """Partial update payload for the authenticated user's profile."""

    nom: str | None = Field(default=None, min_length=1, max_length=50)
    prenom: str | None = Field(default=None, min_length=1, max_length=50)
    telephone: str | None = Field(default=None, max_length=20)
    date_naissance: date | None = None
    commune_residence: str | None = Field(default=None, max_length=100)
    statut: str | None = Field(default=None, max_length=50)
    centres_interet: str | None = Field(default=None, max_length=1000)
    usager_profile: UsagerProfile | None = None
    chauffeur_profile: ChauffeurProfile | None = None

    @field_validator("nom", "prenom", mode="before")
    @classmethod
    def strip_required_text(cls, value: object) -> object:
        return _clean_text(value, empty_as_none=False)

    @field_validator("telephone", "commune_residence", "statut", "centres_interet", mode="before")
    @classmethod
    def normalize_optional_text(cls, value: object) -> object:
        return _clean_text(value, empty_as_none=True)

    @field_validator("date_naissance")
    @classmethod
    def check_birth_date(cls, value: date | None) -> date | None:
        return validate_birth_date(value)

    @model_validator(mode="after")
    def validate_update_fields(self) -> "UserUpdate":
        if "nom" in self.model_fields_set and self.nom is None:
            raise ValueError("nom cannot be null")
        if "prenom" in self.model_fields_set and self.prenom is None:
            raise ValueError("prenom cannot be null")
        if self.usager_profile is not None and self.chauffeur_profile is not None:
            raise ValueError("Cannot provide both usager_profile and chauffeur_profile")
        return self


class UserLogin(BaseModel):
    email: str = Field(..., min_length=3, max_length=100)
    mot_de_passe: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        return validate_email_format(value)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


class ForgotPasswordRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=100)

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        return validate_email_format(value)


class ForgotPasswordResponse(BaseModel):
    message: str
    reset_token: str | None = None


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=20, max_length=2048)
    new_password: str = Field(..., min_length=8, max_length=128)


class UserRead(UserBase):
    model_config = ConfigDict(from_attributes=True, frozen=True)

    id_utilisateur: int
    date_creation: date
    usager_profile: UsagerProfile | None = None
    chauffeur_profile: ChauffeurProfile | None = None


class UserRecord(UserRead):
    mot_de_passe_hash: str

    def to_read(self) -> UserRead:
        """Return a public UserRead projection without the password hash."""
        return UserRead(
            id_utilisateur=self.id_utilisateur,
            nom=self.nom,
            prenom=self.prenom,
            email=self.email,
            telephone=self.telephone,
            date_naissance=self.date_naissance,
            commune_residence=self.commune_residence,
            statut=self.statut,
            centres_interet=self.centres_interet,
            type_profil=self.type_profil,
            date_creation=self.date_creation,
            usager_profile=self.usager_profile,
            chauffeur_profile=self.chauffeur_profile,
        )


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105
    expires_in: int
    user: UserRead


class UserDataExport(BaseModel):
    """Machine-readable RGPD export (Articles 15 & 20) of the user's personal data."""

    exported_at: datetime
    legal_basis_notice: str
    profile: UserRead
    demarches: list[dict[str, Any]]
    favoris: list[dict[str, Any]]
    role_requests: list[dict[str, Any]]
    points_proposes: list[dict[str, Any]]
    live_tracking_policy: str
