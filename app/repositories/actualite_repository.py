from abc import ABC, abstractmethod
from datetime import datetime

from app.schemas.actualite import ActualiteCreate, ActualiteRead, ActualiteUpdate


def build_actualite_read(
    *,
    actualite_id: int,
    created_by: int | None,
    actualite_in: ActualiteCreate,
    published_at: datetime,
) -> ActualiteRead:
    """Build an immutable ActualiteRead model from an ActualiteCreate payload."""
    return ActualiteRead(
        id_actualite=actualite_id,
        created_by=created_by,
        date_publication=published_at,
        **actualite_in.model_dump(),
    )


def merge_actualite_update(existing: ActualiteRead, actualite_in: ActualiteUpdate) -> ActualiteRead:
    """Apply a partial update and re-validate the resulting article."""
    merged = existing.model_dump()
    merged.update(actualite_in.model_dump(exclude_unset=True))
    return ActualiteRead.model_validate(merged)


class IActualiteRepository(ABC):
    """Outbound port for news articles (ACTUALITE) persistence."""

    @abstractmethod
    async def list_all(self) -> list[ActualiteRead]:
        """List every article, most recent first."""

    @abstractmethod
    async def get_by_id(self, actualite_id: int) -> ActualiteRead | None:
        """Retrieve an article by ID, or None if absent."""

    @abstractmethod
    async def create(self, actualite_in: ActualiteCreate, created_by: int) -> ActualiteRead:
        """Persist a new article."""

    @abstractmethod
    async def update(
        self, actualite_id: int, actualite_in: ActualiteUpdate
    ) -> ActualiteRead | None:
        """Apply a partial update, or return None if absent."""

    @abstractmethod
    async def delete(self, actualite_id: int) -> bool:
        """Delete an article. Returns True when a record was removed."""


ActualiteRepository = IActualiteRepository
