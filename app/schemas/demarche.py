from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class TypeDemarche(StrEnum):
    CANDIDATURE_EMPLOI = "candidature_emploi"
    PREINSCRIPTION_FORMATION = "preinscription_formation"
    DEMANDE_DEPANNAGE = "demande_depannage"
    RESERVATION_ESPACE = "reservation_espace"
    ORIENTATION_PROJET = "orientation_projet"
    INSCRIPTION_EVENEMENT = "inscription_evenement"
    RESERVATION_TRANSPORT = "reservation_transport"
    DIAGNOSTIC_MOBILITE = "diagnostic_mobilite"


class StatutDemarche(StrEnum):
    EN_ATTENTE = "en_attente"
    EN_COURS = "en_cours"
    VALIDEE = "validee"
    REJETEE = "rejetee"
    TERMINEE = "terminee"


class DemarcheCreate(BaseModel):
    """Payload for registering a new user procedure/démarche."""

    type_demarche: TypeDemarche
    reference_id: int | None = Field(default=None, gt=0)


class DemarcheUpdate(BaseModel):
    """Payload for updating the status of an existing procedure/démarche."""

    statut_demarche: StatutDemarche


class DemarcheRead(BaseModel):
    """Read projection for a user procedure/démarche entry."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id_demarche: int
    id_utilisateur: int
    type_demarche: TypeDemarche
    reference_id: int | None = None
    statut_demarche: StatutDemarche
    date_mise_a_jour: datetime
