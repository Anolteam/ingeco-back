from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TypeContrat(StrEnum):
    CDI = "CDI"
    CDD = "CDD"
    ALTERNANCE = "Alternance"
    STAGE = "Stage"
    IMMERSION = "Immersion PMSMP"
    TEMPS_PARTIEL = "Temps partiel"


class StatutOffre(StrEnum):
    ACTIVE = "active"
    DRAFT = "draft"
    CLOSED = "closed"


def _strip_required_str(value: object) -> object:
    if isinstance(value, str):
        return value.strip()
    return value


def _normalize_optional_str(value: object) -> object:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return value


def _normalize_tags(value: object) -> object:
    if isinstance(value, list):
        return [item.strip() for item in value if isinstance(item, str) and item.strip()]
    return value


class OfferBase(BaseModel):
    intitule_poste: str = Field(..., min_length=1, max_length=150)
    description: str = Field(..., min_length=1, max_length=5000)
    type_contrat: TypeContrat = TypeContrat.CDI
    nom_entreprise: str = Field(..., min_length=1, max_length=150)
    localisation: str = Field(..., min_length=1, max_length=150)
    salaire: str | None = Field(default=None, max_length=100)
    niveau_etude_requis: str | None = Field(default=None, max_length=100)
    contact_recruteur: str | None = Field(default=None, max_length=150)
    date_fermeture_candidature: date | None = None
    statut: StatutOffre = StatutOffre.ACTIVE
    tags: list[str] = Field(default_factory=list)

    @field_validator(
        "intitule_poste", "description", "nom_entreprise", "localisation", mode="before"
    )
    @classmethod
    def strip_required_fields(cls, value: object) -> object:
        return _strip_required_str(value)

    @field_validator("salaire", "niveau_etude_requis", "contact_recruteur", mode="before")
    @classmethod
    def normalize_optional_fields(cls, value: object) -> object:
        return _normalize_optional_str(value)

    @field_validator("tags", mode="before")
    @classmethod
    def normalize_tags(cls, value: object) -> object:
        return _normalize_tags(value)


class OfferCreate(OfferBase):
    """Payload for creating a new employment offer."""


class OfferUpdate(BaseModel):
    """Payload for updating an existing employment offer."""

    intitule_poste: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = Field(default=None, min_length=1, max_length=5000)
    type_contrat: TypeContrat | None = None
    nom_entreprise: str | None = Field(default=None, min_length=1, max_length=150)
    localisation: str | None = Field(default=None, min_length=1, max_length=150)
    salaire: str | None = Field(default=None, max_length=100)
    niveau_etude_requis: str | None = Field(default=None, max_length=100)
    contact_recruteur: str | None = Field(default=None, max_length=150)
    date_fermeture_candidature: date | None = None
    statut: StatutOffre | None = None
    tags: list[str] | None = None

    @field_validator(
        "intitule_poste", "description", "nom_entreprise", "localisation", mode="before"
    )
    @classmethod
    def strip_required_fields(cls, value: object) -> object:
        return _strip_required_str(value)

    @field_validator("salaire", "niveau_etude_requis", "contact_recruteur", mode="before")
    @classmethod
    def normalize_optional_fields(cls, value: object) -> object:
        return _normalize_optional_str(value)

    @field_validator("tags", mode="before")
    @classmethod
    def normalize_tags(cls, value: object) -> object:
        return _normalize_tags(value)


class OfferRead(OfferBase):
    """Read projection for an employment offer."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id_offre: int
    created_by: int | None = None
    date_publication: date
    updated_at: datetime
