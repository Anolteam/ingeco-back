import re
from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def validate_email_format(value: str) -> str:
    """Normalize and validate an email address without external dependencies."""
    normalized = value.strip().lower()
    if len(normalized) > 100 or not _EMAIL_REGEX.match(normalized):
        raise ValueError("Invalid email format")
    return normalized


class TypeProfil(StrEnum):
    USAGER = "usager"
    CHAUFFEUR = "chauffeur"
    PARTENAIRE = "partenaire"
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
    type_profil: TypeProfil = TypeProfil.USAGER

    @field_validator("nom", "prenom", mode="before")
    @classmethod
    def strip_required_text(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        return validate_email_format(value)


class UserRegister(UserBase):
    mot_de_passe: str = Field(..., min_length=8, max_length=128)
    usager_profile: UsagerProfile | None = None
    chauffeur_profile: ChauffeurProfile | None = None

    @model_validator(mode="after")
    def validate_profile_specialization(self) -> "UserRegister":
        if self.type_profil != TypeProfil.USAGER and self.usager_profile is not None:
            raise ValueError("usager_profile is only valid when type_profil is 'usager'")
        if self.type_profil != TypeProfil.CHAUFFEUR and self.chauffeur_profile is not None:
            raise ValueError("chauffeur_profile is only valid when type_profil is 'chauffeur'")
        if self.type_profil == TypeProfil.USAGER and self.usager_profile is None:
            object.__setattr__(self, "usager_profile", UsagerProfile())
        return self


class UserLogin(BaseModel):
    email: str = Field(..., min_length=3, max_length=100)
    mot_de_passe: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        return validate_email_format(value)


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
