from abc import ABC, abstractmethod
from datetime import date, datetime

from app.schemas.offer import OfferCreate, OfferRead, OfferUpdate


def build_offer_read(
    *,
    offer_id: int,
    created_by: int,
    offer_in: OfferCreate,
    pub_date: date,
    updated_at: datetime,
) -> OfferRead:
    """Build an immutable OfferRead model from an OfferCreate payload."""
    return OfferRead(
        id_offre=offer_id,
        created_by=created_by,
        **offer_in.model_dump(exclude={"tags"}),
        date_publication=pub_date,
        tags=list(offer_in.tags),
        updated_at=updated_at,
    )


class IOfferRepository(ABC):
    """Outbound port for employment offer persistence."""

    @abstractmethod
    async def list_all(self) -> list[OfferRead]:
        """Return all stored employment offers."""

    @abstractmethod
    async def get_by_id(self, offer_id: int) -> OfferRead | None:
        """Return a single employment offer by its identifier, or None."""

    @abstractmethod
    async def create(self, offer_in: OfferCreate, created_by: int) -> OfferRead:
        """Persist a new employment offer owned by the given user ID."""

    @abstractmethod
    async def update(self, offer_id: int, offer_in: OfferUpdate) -> OfferRead | None:
        """Apply partial updates to an existing employment offer."""

    @abstractmethod
    async def delete(self, offer_id: int) -> bool:
        """Delete an employment offer by ID and return whether it existed."""


# Alias for clean architecture conventions
OfferRepository = IOfferRepository
