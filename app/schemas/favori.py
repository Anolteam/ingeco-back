from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class TypeEntiteFavori(StrEnum):
    EMPLOI = "emploi"
    FORMATION = "formation"
    EVENEMENT = "evenement"
    ATELIER = "atelier"
    GUIDE_PRATIQUE = "guide_pratique"


class FavoriCreate(BaseModel):
    """Payload for bookmarking an entity in the user's favorites."""

    type_entite: TypeEntiteFavori
    id_entite: int = Field(..., gt=0)


class FavoriRead(BaseModel):
    """Read projection for a user favorite entry."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id_favori: int
    id_utilisateur: int
    type_entite: TypeEntiteFavori
    id_entite: int
    date_ajout: datetime
