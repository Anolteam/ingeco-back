from abc import ABC, abstractmethod

from app.schemas.evenement import InscriptionRead, StatutInscription

ACTIVE_STATUSES = frozenset({StatutInscription.CONFIRMEE, StatutInscription.PRESENT})


class IInscriptionRepository(ABC):
    """Outbound port for event registrations (INSCRIPTION_EVENEMENT) persistence."""

    @abstractmethod
    async def list_by_user(self, user_id: int) -> list[InscriptionRead]:
        """List a user's registrations, most recent first."""

    @abstractmethod
    async def get_active(self, evenement_id: int, user_id: int) -> InscriptionRead | None:
        """Return the user's active (non-cancelled) registration to an event, if any."""

    @abstractmethod
    async def count_active(self, evenement_ids: list[int]) -> dict[int, int]:
        """Count active registrations per event for the given event IDs."""

    @abstractmethod
    async def create(self, evenement_id: int, user_id: int) -> InscriptionRead:
        """Persist a confirmed registration."""

    @abstractmethod
    async def update_status(
        self,
        inscription_id: int,
        statut: StatutInscription,
    ) -> InscriptionRead | None:
        """Update a registration status, or return None if absent."""

    @abstractmethod
    async def delete_by_evenement(self, evenement_id: int) -> int:
        """Remove every registration attached to an event."""


InscriptionRepository = IInscriptionRepository
