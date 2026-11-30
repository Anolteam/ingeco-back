from abc import ABC, abstractmethod

from app.schemas.evenement import EvenementCreate, EvenementRead, EvenementUpdate


def build_evenement_read(
    *,
    evenement_id: int,
    created_by: int | None,
    evenement_in: EvenementCreate,
) -> EvenementRead:
    """Build an immutable EvenementRead model from an EvenementCreate payload."""
    return EvenementRead(
        id_evenement=evenement_id,
        created_by=created_by,
        **evenement_in.model_dump(),
    )


def merge_evenement_update(existing: EvenementRead, evenement_in: EvenementUpdate) -> EvenementRead:
    """Apply a partial update and re-validate the resulting event."""
    merged = existing.model_dump(exclude={"places_restantes", "complet"})
    merged.update(evenement_in.model_dump(exclude_unset=True))
    return EvenementRead.model_validate(merged)


class IEvenementRepository(ABC):
    """Outbound port for agenda events (EVENEMENT_AGENDA) persistence."""

    @abstractmethod
    async def list_all(self) -> list[EvenementRead]:
        """List every event ordered by start date ascending."""

    @abstractmethod
    async def get_by_id(self, evenement_id: int) -> EvenementRead | None:
        """Retrieve an event by ID, or None if absent."""

    @abstractmethod
    async def create(self, evenement_in: EvenementCreate, created_by: int) -> EvenementRead:
        """Persist a new event."""

    @abstractmethod
    async def update(
        self, evenement_id: int, evenement_in: EvenementUpdate
    ) -> EvenementRead | None:
        """Apply a partial update to an event, or return None if absent."""

    @abstractmethod
    async def delete(self, evenement_id: int) -> bool:
        """Delete an event. Returns True when a record was removed."""


EvenementRepository = IEvenementRepository
