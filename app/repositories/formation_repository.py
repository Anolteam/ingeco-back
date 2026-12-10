from abc import ABC, abstractmethod

from app.schemas.formation import (
    FormationCreate,
    FormationRead,
    FormationUpdate,
    PreinscriptionAdminRead,
    PreinscriptionCreate,
    PreinscriptionUpdate,
    StatutPreinscription,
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
        self, formation_id: int, preinscription_in: PreinscriptionCreate, user_id: int
    ) -> PreinscriptionAdminRead:
        """Persist interest; only previously withdrawn requests allow a new submission."""

    @abstractmethod
    async def get_user_preinscription(
        self, formation_id: int, user_id: int
    ) -> PreinscriptionAdminRead | None:
        """Return the account's latest request for a formation, or None."""

    @abstractmethod
    async def withdraw_preinscription(
        self, formation_id: int, user_id: int
    ) -> PreinscriptionAdminRead | None:
        """Withdraw the account's latest pending request, keeping its history."""

    @abstractmethod
    async def list_preinscriptions(
        self,
        formation_id: int | None = None,
        statut: StatutPreinscription | None = None,
    ) -> list[PreinscriptionAdminRead]:
        """Return preinscriptions, optionally filtered by formation and status."""

    @abstractmethod
    async def update_preinscription(
        self, preinscription_id: int, preinscription_in: PreinscriptionUpdate
    ) -> PreinscriptionAdminRead | None:
        """Update the follow-up fields, returning None when the request does not exist."""
