from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator


class TypeEvenement(StrEnum):
    """Thematic category used to filter the territorial agenda."""

    EMPLOI = "emploi"
    FORMATION = "formation"
    CULTURE = "culture"
    JEUNESSE = "jeunesse"
    ENTREPRENEURIAT = "entrepreneuriat"
    NUMERIQUE = "numerique"


class FormatEvenement(StrEnum):
    """Format of the event (workshop, masterclass, forum...)."""

    ATELIER = "atelier"
    MASTERCLASS = "masterclass"
    FORUM = "forum"
    REUNION_INFORMATION = "reunion_information"
    AUTRE = "autre"


class PublicCible(StrEnum):
    TOUS = "tous"
    JEUNES = "jeunes"
    ADULTES_INSERTION = "adultes_insertion"
    PORTEURS_PROJETS = "porteurs_projets"
    HABITANTS = "habitants"


class StatutInscription(StrEnum):
    CONFIRMEE = "confirmee"
    ANNULEE = "annulee"
    PRESENT = "present"


def to_naive_local(value: datetime) -> datetime:
    """Agenda datetimes are stored as naive local times (MySQL DATETIME semantics)."""
    if value.tzinfo is not None:
        return value.astimezone().replace(tzinfo=None)
    return value


def _strip_required_str(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


def _normalize_optional_str(value: object) -> object:
    if isinstance(value, str):
        return value.strip() or None
    return value


def _normalize_intervenants(value: object) -> object:
    if isinstance(value, list):
        return [item.strip() for item in value if isinstance(item, str) and item.strip()]
    return value


def _normalize_datetime(value: object) -> object:
    return to_naive_local(value) if isinstance(value, datetime) else value


def ensure_valid_period(date_debut: datetime, date_fin: datetime | None) -> None:
    if date_fin is not None and date_fin < date_debut:
        raise ValueError("date_fin must be greater than or equal to date_debut")


class _EvenementFieldsNormalizer(BaseModel):
    @field_validator("titre", "lieu", mode="before", check_fields=False)
    @classmethod
    def strip_required_fields(cls, value: object) -> object:
        return _strip_required_str(value)

    @field_validator("description", "informations_acces", mode="before", check_fields=False)
    @classmethod
    def normalize_optional_fields(cls, value: object) -> object:
        return _normalize_optional_str(value)

    @field_validator("intervenants", mode="before", check_fields=False)
    @classmethod
    def normalize_intervenants(cls, value: object) -> object:
        return _normalize_intervenants(value)

    @field_validator("date_debut", "date_fin", mode="after", check_fields=False)
    @classmethod
    def normalize_datetimes(cls, value: object) -> object:
        return _normalize_datetime(value)


class EvenementBase(_EvenementFieldsNormalizer):
    titre: str = Field(..., min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=5000)
    type_evenement: TypeEvenement
    format_evenement: FormatEvenement = FormatEvenement.ATELIER
    date_debut: datetime
    date_fin: datetime | None = None
    lieu: str = Field(..., min_length=1, max_length=255)
    informations_acces: str | None = Field(default=None, max_length=500)
    intervenants: list[str] = Field(default_factory=list, max_length=20)
    nb_places_max: int = Field(default=20, ge=1, le=10000)
    public_cible: PublicCible = PublicCible.TOUS

    @model_validator(mode="after")
    def check_period(self) -> "EvenementBase":
        ensure_valid_period(self.date_debut, self.date_fin)
        return self


class EvenementCreate(EvenementBase):
    """Payload for publishing a new agenda event (workshop, masterclass, forum...)."""


class EvenementUpdate(_EvenementFieldsNormalizer):
    """Partial payload for updating an agenda event."""

    titre: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=5000)
    type_evenement: TypeEvenement | None = None
    format_evenement: FormatEvenement | None = None
    date_debut: datetime | None = None
    date_fin: datetime | None = None
    lieu: str | None = Field(default=None, min_length=1, max_length=255)
    informations_acces: str | None = Field(default=None, max_length=500)
    intervenants: list[str] | None = Field(default=None, max_length=20)
    nb_places_max: int | None = Field(default=None, ge=1, le=10000)
    public_cible: PublicCible | None = None


class EvenementRead(EvenementBase):
    """Read projection of an agenda event, enriched with registration counters."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id_evenement: int
    created_by: int | None = None
    nb_inscrits: int = Field(default=0, ge=0)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def places_restantes(self) -> int:
        return max(self.nb_places_max - self.nb_inscrits, 0)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def complet(self) -> bool:
        return self.nb_inscrits >= self.nb_places_max


class InscriptionRead(BaseModel):
    """Read projection of a user's registration to an agenda event."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id_inscription: int
    id_evenement: int
    id_utilisateur: int
    date_inscription: datetime
    statut_inscription: StatutInscription


class EvenementFilters(BaseModel):
    """Query filters for the agenda listing (calendar view, type chips, search)."""

    type_evenement: TypeEvenement | None = None
    format_evenement: FormatEvenement | None = None
    public_cible: PublicCible | None = None
    date_min: date | None = Field(default=None, description="Start day (inclusive)")
    date_max: date | None = Field(default=None, description="End day (inclusive)")
    search: str | None = Field(default=None, max_length=100)
    a_venir: bool = Field(default=False, description="Only events not yet finished")
