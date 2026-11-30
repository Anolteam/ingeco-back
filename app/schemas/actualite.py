from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CategorieActualite(StrEnum):
    """Kind of news published in the ecosystem feed."""

    ARTICLE = "article"
    ALERTE_RECRUTEMENT = "alerte_recrutement"
    NOUVEAUTE_PARTENAIRE = "nouveaute_partenaire"


def _strip_required_str(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


def _normalize_optional_str(value: object) -> object:
    if isinstance(value, str):
        return value.strip() or None
    return value


def _check_image_url(value: str | None) -> str | None:
    if value is not None and not value.startswith(("https://", "http://", "/")):
        raise ValueError("image_url must be an http(s) URL or an absolute path")
    return value


class _ActualiteFieldsNormalizer(BaseModel):
    @field_validator("titre", "contenu", mode="before", check_fields=False)
    @classmethod
    def strip_required_fields(cls, value: object) -> object:
        return _strip_required_str(value)

    @field_validator("image_url", "source", mode="before", check_fields=False)
    @classmethod
    def normalize_optional_fields(cls, value: object) -> object:
        return _normalize_optional_str(value)

    @field_validator("image_url", mode="after", check_fields=False)
    @classmethod
    def validate_image_url(cls, value: str | None) -> str | None:
        return _check_image_url(value)


class ActualiteBase(_ActualiteFieldsNormalizer):
    titre: str = Field(..., min_length=1, max_length=200)
    contenu: str = Field(..., min_length=1, max_length=10000)
    categorie: CategorieActualite = CategorieActualite.ARTICLE
    image_url: str | None = Field(default=None, max_length=255)
    source: str | None = Field(default=None, max_length=150)


class ActualiteCreate(ActualiteBase):
    """Payload for publishing a news article."""


class ActualiteUpdate(_ActualiteFieldsNormalizer):
    """Partial payload for updating a news article."""

    titre: str | None = Field(default=None, min_length=1, max_length=200)
    contenu: str | None = Field(default=None, min_length=1, max_length=10000)
    categorie: CategorieActualite | None = None
    image_url: str | None = Field(default=None, max_length=255)
    source: str | None = Field(default=None, max_length=150)


class ActualiteRead(ActualiteBase):
    """Read projection of a news article."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id_actualite: int
    created_by: int | None = None
    date_publication: datetime
