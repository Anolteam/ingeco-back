from abc import ABC, abstractmethod
from datetime import datetime

from app.schemas.demarche import DemarcheCreate, DemarcheRead, StatutDemarche, TypeDemarche


def build_demarche_read(
    *,
    demarche_id: int,
    user_id: int,
    demarche_in: DemarcheCreate,
    updated_at: datetime,
) -> DemarcheRead:
    """Build an immutable DemarcheRead model from a DemarcheCreate payload."""
    return DemarcheRead(
        id_demarche=demarche_id,
        id_utilisateur=user_id,
        type_demarche=demarche_in.type_demarche,
        reference_id=demarche_in.reference_id,
        statut_demarche=StatutDemarche.EN_ATTENTE,
        date_mise_a_jour=updated_at,
    )


class IDemarcheRepository(ABC):
    """Outbound port for user procedure history (HISTORIQUE_DEMARCHE) persistence."""

    @abstractmethod
    async def list_by_user(
        self,
        user_id: int,
        type_demarche: TypeDemarche | None = None,
        statut_demarche: StatutDemarche | None = None,
    ) -> list[DemarcheRead]:
        """List procedures owned by a user, ordered chronologically descending."""

    @abstractmethod
    async def get_by_id(self, demarche_id: int) -> DemarcheRead | None:
        """Retrieve a single procedure record by ID, or None if absent."""

    @abstractmethod
    async def create(self, user_id: int, demarche_in: DemarcheCreate) -> DemarcheRead:
        """Persist a new procedure tracking record for the specified user."""

    @abstractmethod
    async def update_status(
        self,
        demarche_id: int,
        statut_demarche: StatutDemarche,
    ) -> DemarcheRead | None:
        """Update the status and modification timestamp of an existing procedure."""

    @abstractmethod
    async def delete_by_user(self, user_id: int) -> int:
        """Remove all procedure records belonging to the specified user."""


# Alias for clean architecture conventions
DemarcheRepository = IDemarcheRepository
