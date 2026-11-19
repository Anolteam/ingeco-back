from abc import ABC, abstractmethod

from app.schemas.formation import (
    FormationCreate,
    FormationRead,
    FormationUpdate,
    PreinscriptionCreate,
    PreinscriptionRead,
)


class IFormationRepository(ABC):
    """Outbound port for the training catalogue and its expressions of interest."""

    @abstractmethod
    async def list_all(self) -> list[FormationRead]:
        """Return all formations."""

    @abstractmethod
    async def get_by_id(self, formation_id: int) -> FormationRead | None:
        """Return a formation or None."""

    @abstractmethod
    async def create(self, formation_in: FormationCreate) -> FormationRead:
        """Persist a new formation."""

    @abstractmethod
    async def update(
        self, formation_id: int, formation_in: FormationUpdate
    ) -> FormationRead | None:
        """Apply supplied fields, returning None when the formation does not exist."""

    @abstractmethod
    async def delete(self, formation_id: int) -> bool:
        """Delete a formation, rejecting deletion when preinscriptions reference it."""

    @abstractmethod
    async def create_preinscription(
        self, formation_id: int, preinscription_in: PreinscriptionCreate
    ) -> PreinscriptionRead:
        """Persist interest; reject missing formations and duplicate formation/email pairs."""

    @abstractmethod
    async def list_preinscriptions(
        self, formation_id: int | None = None
    ) -> list[PreinscriptionRead]:
        """Return all preinscriptions, optionally restricted to one formation."""
