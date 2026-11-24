from datetime import UTC, datetime

from app.core.config import settings
from app.core.exceptions import ConflictException
from app.repositories.favori_repository import IFavoriRepository
from app.repositories.mysql_favori_repository import MySQLFavoriRepository
from app.repositories.mysql_user_repository import open_mysql_connection
from app.schemas.favori import FavoriCreate, FavoriRead, TypeEntiteFavori


class InMemoryFavoriRepository(IFavoriRepository):
    """In-memory user favorites store implementing IFavoriRepository."""

    def __init__(self) -> None:
        self._items: dict[int, FavoriRead] = {}
        self._next_id: int = 1

    async def list_by_user(
        self,
        user_id: int,
        type_entite: TypeEntiteFavori | None = None,
    ) -> list[FavoriRead]:
        matches = [
            item
            for item in self._items.values()
            if item.id_utilisateur == user_id
            and (type_entite is None or item.type_entite == type_entite)
        ]
        return sorted(matches, key=lambda item: (item.date_ajout, item.id_favori), reverse=True)

    async def get_by_id(self, favori_id: int) -> FavoriRead | None:
        return self._items.get(favori_id)

    async def exists(
        self,
        user_id: int,
        type_entite: TypeEntiteFavori,
        id_entite: int,
    ) -> bool:
        return any(
            item.id_utilisateur == user_id
            and item.type_entite == type_entite
            and item.id_entite == id_entite
            for item in self._items.values()
        )

    async def create(self, user_id: int, favori_in: FavoriCreate) -> FavoriRead:
        if await self.exists(user_id, favori_in.type_entite, favori_in.id_entite):
            raise ConflictException("Favorite already exists")

        favori_id = self._next_id
        self._next_id += 1
        record = FavoriRead(
            id_favori=favori_id,
            id_utilisateur=user_id,
            type_entite=favori_in.type_entite,
            id_entite=favori_in.id_entite,
            date_ajout=datetime.now(UTC),
        )
        self._items[favori_id] = record
        return record

    async def delete(self, favori_id: int) -> bool:
        return self._items.pop(favori_id, None) is not None

    async def delete_by_user(self, user_id: int) -> int:
        target_ids = [
            favori_id for favori_id, item in self._items.items() if item.id_utilisateur == user_id
        ]
        for favori_id in target_ids:
            del self._items[favori_id]
        return len(target_ids)


_global_favori_repo = InMemoryFavoriRepository()


def get_favori_repository() -> IFavoriRepository:
    if settings.DATABASE_HOST:
        return MySQLFavoriRepository(connection_factory=open_mysql_connection)
    return _global_favori_repo
