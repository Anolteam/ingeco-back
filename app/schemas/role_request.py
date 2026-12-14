from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.evenement import _normalize_optional_str, _strip_required_str
from app.schemas.user import TypeProfil


class RoleDemande(StrEnum):
    """Target role requested by an usager from their profile."""

    CHAUFFEUR = "chauffeur"
    PARTENAIRE = "partenaire"


class StatutRoleRequest(StrEnum):
    """Moderation status for a role-upgrade request."""

    EN_ATTENTE = "en_attente"
    APPROUVEE = "approuvee"
    REFUSEE = "refusee"


class RoleRequestCreate(BaseModel):
    """Payload submitted by an usager explaining why they apply and what they offer."""

    role_souhaite: RoleDemande
    motivation: str = Field(..., min_length=15, max_length=1500)
    offre_proposee: str = Field(..., min_length=10, max_length=1500)
    structure_nom: str | None = Field(default=None, max_length=150)
    telephone_contact: str | None = Field(default=None, max_length=20)

    @field_validator("motivation", "offre_proposee", mode="before")
    @classmethod
    def strip_required_texts(cls, value: object) -> object:
        return _strip_required_str(value)

    @field_validator("structure_nom", "telephone_contact", mode="before")
    @classmethod
    def normalize_optional_texts(cls, value: object) -> object:
        return _normalize_optional_str(value)


class RoleRequestDecision(BaseModel):
    """Moderator or admin decision on a pending role-upgrade request."""

    statut: Literal[StatutRoleRequest.APPROUVEE, StatutRoleRequest.REFUSEE]
    commentaire_moderation: str | None = Field(default=None, max_length=500)

    @field_validator("commentaire_moderation", mode="before")
    @classmethod
    def normalize_comment(cls, value: object) -> object:
        return _normalize_optional_str(value)


class RoleRequestRead(BaseModel):
    """Persisted role-upgrade request projection."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id_demande: int
    id_utilisateur: int
    nom_utilisateur: str
    email_utilisateur: str
    role_actuel: TypeProfil
    role_souhaite: RoleDemande
    motivation: str
    offre_proposee: str
    structure_nom: str | None = None
    telephone_contact: str | None = None
    statut: StatutRoleRequest
    commentaire_moderation: str | None = None
    date_creation: datetime
    date_decision: datetime | None = None
