from abc import ABC, abstractmethod

from app.schemas.espace_numerique import (
    EquipementCreate,
    EquipementRead,
    EquipementUpdate,
    ReservationCreate,
    ReservationDecision,
    ReservationRead,
    RessourceCreate,
    RessourceRead,
    RessourceUpdate,
    StatutReservation,
)


class IEspaceNumeriqueRepository(ABC):
    """Storage port for equipment, digital content and reservation requests."""

    @abstractmethod
    async def list_equipements(self) -> list[EquipementRead]:
        """Return equipment catalogue entries."""

    @abstractmethod
    async def get_equipement(self, equipement_id: int) -> EquipementRead | None:
        """Return one equipment entry or None."""

    @abstractmethod
    async def create_equipement(self, data: EquipementCreate) -> EquipementRead:
        """Create a physical unit."""

    @abstractmethod
    async def update_equipement(
        self, equipement_id: int, data: EquipementUpdate
    ) -> EquipementRead | None:
        """Update equipment while preserving reservation integrity."""

    @abstractmethod
    async def delete_equipement(self, equipement_id: int) -> bool:
        """Delete equipment only if it has no reservation history."""

    @abstractmethod
    async def list_ressources(self) -> list[RessourceRead]:
        """Return digital tools and editorial resources."""

    @abstractmethod
    async def get_ressource(self, ressource_id: int) -> RessourceRead | None:
        """Return one resource or None."""

    @abstractmethod
    async def create_ressource(self, data: RessourceCreate) -> RessourceRead:
        """Create a resource."""

    @abstractmethod
    async def update_ressource(
        self, ressource_id: int, data: RessourceUpdate
    ) -> RessourceRead | None:
        """Apply supplied resource fields."""

    @abstractmethod
    async def delete_ressource(self, ressource_id: int) -> bool:
        """Delete a resource and report whether it existed."""

    @abstractmethod
    async def create_reservation(self, data: ReservationCreate, user_id: int) -> ReservationRead:
        """Atomically check equipment, availability and duplicates before creating a request."""

    @abstractmethod
    async def get_reservation(self, reservation_id: int) -> ReservationRead | None:
        """Return a reservation, including terminal requests, or None."""

    @abstractmethod
    async def list_reservations(
        self,
        *,
        user_id: int | None = None,
        equipement_id: int | None = None,
        statut: StatutReservation | None = None,
    ) -> list[ReservationRead]:
        """Filter reservations; user_id scopes private results to one account."""

    @abstractmethod
    async def decide_reservation(
        self, reservation_id: int, decision: ReservationDecision
    ) -> ReservationRead | None:
        """Atomically decide a pending request; never confirm overlapping reservations."""

    @abstractmethod
    async def cancel_reservation(self, reservation_id: int) -> ReservationRead | None:
        """Cancel an active reservation, retaining its history and freeing its slot."""
