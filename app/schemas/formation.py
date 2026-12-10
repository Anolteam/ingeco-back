from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.user import validate_email_format


class CategorieFormation(StrEnum):
    FORMATION = "formation"
    COMPETENCES_CLES = "competences_cles"
    REMISE_A_NIVEAU = "remise_a_niveau"


class StatutPreinscription(StrEnum):
    NOUVELLE = "nouvelle"
    EN_COURS = "en_cours"
    TRAITEE = "traitee"
    REFUSEE = "refusee"
    RETIREE = "retiree"


class FormationBase(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    titre: str = Field(..., min_length=1, max_length=150)
    description: str = Field(..., min_length=1, max_length=5000)
    objectifs: str = Field(..., min_length=1, max_length=3000)
    prerequis: str = Field(..., min_length=1, max_length=2000)
    duree: str = Field(..., min_length=1, max_length=100)
    prise_en_charge_financiere: str = Field(..., min_length=1, max_length=2000)
    categorie: CategorieFormation = CategorieFormation.FORMATION


class FormationCreate(FormationBase):
    """Public catalogue content managed by administrators."""


class FormationUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    titre: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = Field(default=None, min_length=1, max_length=5000)
    objectifs: str | None = Field(default=None, min_length=1, max_length=3000)
    prerequis: str | None = Field(default=None, min_length=1, max_length=2000)
    duree: str | None = Field(default=None, min_length=1, max_length=100)
    prise_en_charge_financiere: str | None = Field(default=None, min_length=1, max_length=2000)
    categorie: CategorieFormation | None = None

    @field_validator("*", mode="before")
    @classmethod
    def reject_explicit_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("Formation fields cannot be null; omit unchanged fields")
        return value

    @model_validator(mode="after")
    def require_changes(self) -> "FormationUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one formation field must be provided")
        return self


class FormationRead(FormationBase):
    model_config = ConfigDict(frozen=True, from_attributes=True)

    id_formation: int
    created_at: datetime
    updated_at: datetime


class PreinscriptionCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    nom: str = Field(..., min_length=1, max_length=50)
    prenom: str = Field(..., min_length=1, max_length=50)
    email: str = Field(..., min_length=3, max_length=100)
    telephone: str | None = Field(default=None, max_length=20)
    message: str | None = Field(default=None, max_length=2000)

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        return validate_email_format(value)

    @field_validator("telephone", "message")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        return value or None


class PreinscriptionRead(PreinscriptionCreate):
    model_config = ConfigDict(frozen=True, from_attributes=True)

    id_preinscription: int
    id_formation: int
    id_utilisateur: int
    statut: StatutPreinscription = StatutPreinscription.NOUVELLE
    created_at: datetime
    updated_at: datetime


class PreinscriptionAdminRead(PreinscriptionRead):
    note_interne: str | None = None


class PreinscriptionUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    statut: StatutPreinscription | None = None
    note_interne: str | None = Field(default=None, max_length=2000)

    @field_validator("statut", mode="before")
    @classmethod
    def reject_null_status(cls, value: object) -> object:
        if value is None:
            raise ValueError("Preinscription status cannot be null")
        if value == StatutPreinscription.RETIREE:
            raise ValueError("Only the applicant can withdraw a preinscription")
        return value

    @field_validator("note_interne")
    @classmethod
    def normalize_note(cls, value: str | None) -> str | None:
        return value or None

    @model_validator(mode="after")
    def require_changes(self) -> "PreinscriptionUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one preinscription field must be provided")
        return self
