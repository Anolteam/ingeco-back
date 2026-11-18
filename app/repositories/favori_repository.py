from abc import ABC, abstractmethod

from app.schemas.favori import FavoriCreate, FavoriRead, TypeEntiteFavori


class IFavoriRepository(ABC):
    """Outbound port for user favorite persistence."""

    @abstractmethod
    async def list_by_user(
        self,
        user_id: int,
        type_entite: TypeEntiteFavori | None = None,
    ) -> list[FavoriRead]:
        """Return favorites belonging to a user, optionally filtered by entity type."""

    @abstractmethod
    async def get_by_id(self, favori_id: int) -> FavoriRead | None:
        """Return a single favorite by its identifier, or None if missing."""

    @abstractmethod
    async def exists(
        self,
        user_id: int,
        type_entite: TypeEntiteFavori,
        id_entite: int,
    ) -> bool:
        """Return whether the user has already bookmarked the specified entity."""

    @abstractmethod
    async def create(self, user_id: int, favori_in: FavoriCreate) -> FavoriRead:
        """Persist a new favorite entry for the given user."""

    @abstractmethod
    async def delete(self, favori_id: int) -> bool:
        """Delete a favorite entry by ID and return whether it existed."""

    @abstractmethod
    async def delete_by_user(self, user_id: int) -> int:
        """Delete all favorite entries for the given user and return the removed count."""


# Alias for clean architecture conventions
FavoriRepository = IFavoriRepository
