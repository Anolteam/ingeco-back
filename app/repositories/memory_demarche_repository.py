from datetime import UTC, datetime

from app.core.config import settings
from app.repositories.demarche_repository import IDemarcheRepository, build_demarche_read
from app.repositories.mysql_demarche_repository import MySQLDemarcheRepository
from app.repositories.mysql_user_repository import open_mysql_connection
from app.schemas.demarche import DemarcheCreate, DemarcheRead, StatutDemarche, TypeDemarche


class InMemoryDemarcheRepository(IDemarcheRepository):
    """In-memory procedure tracking store implementing IDemarcheRepository."""

    def __init__(self) -> None:
        self._items: dict[int, DemarcheRead] = {}
        self._next_id: int = 1

    async def list_by_user(
        self,
        user_id: int,
        type_demarche: TypeDemarche | None = None,
        statut_demarche: StatutDemarche | None = None,
    ) -> list[DemarcheRead]:
        results = [
            item
            for item in self._items.values()
            if item.id_utilisateur == user_id
            and (type_demarche is None or item.type_demarche == type_demarche)
            and (statut_demarche is None or item.statut_demarche == statut_demarche)
        ]
        return sorted(
            results,
            key=lambda item: (item.date_mise_a_jour, item.id_demarche),
            reverse=True,
        )

    async def get_by_id(self, demarche_id: int) -> DemarcheRead | None:
        return self._items.get(demarche_id)

    async def create(self, user_id: int, demarche_in: DemarcheCreate) -> DemarcheRead:
        demarche_id = self._next_id
        self._next_id += 1
        record = build_demarche_read(
            demarche_id=demarche_id,
            user_id=user_id,
            demarche_in=demarche_in,
            updated_at=datetime.now(UTC),
        )
        self._items[demarche_id] = record
        return record

    async def update_status(
        self,
        demarche_id: int,
        statut_demarche: StatutDemarche,
    ) -> DemarcheRead | None:
        existing = self._items.get(demarche_id)
        if existing is None:
            return None

        updated = existing.model_copy(
            update={
                "statut_demarche": statut_demarche,
                "date_mise_a_jour": datetime.now(UTC),
            }
        )
        self._items[demarche_id] = updated
        return updated

    async def delete_by_user(self, user_id: int) -> int:
        matching_ids = [
            item_id for item_id, item in self._items.items() if item.id_utilisateur == user_id
        ]
        for item_id in matching_ids:
            del self._items[item_id]
        return len(matching_ids)


_global_demarche_repo = InMemoryDemarcheRepository()


def get_demarche_repository() -> IDemarcheRepository:
    if settings.DATABASE_HOST:
        return MySQLDemarcheRepository(connection_factory=open_mysql_connection)
    return _global_demarche_repo
