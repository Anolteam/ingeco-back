from datetime import datetime

from app.core.config import settings
from app.repositories.inscription_repository import ACTIVE_STATUSES, IInscriptionRepository
from app.repositories.mysql_inscription_repository import MySQLInscriptionRepository
from app.repositories.mysql_user_repository import open_mysql_connection
from app.schemas.evenement import InscriptionRead, StatutInscription


class InMemoryInscriptionRepository(IInscriptionRepository):
    """In-memory registration store implementing IInscriptionRepository."""

    def __init__(self) -> None:
        self._items: dict[int, InscriptionRead] = {}
        self._next_id: int = 1

    async def list_by_user(self, user_id: int) -> list[InscriptionRead]:
        results = [item for item in self._items.values() if item.id_utilisateur == user_id]
        return sorted(
            results,
            key=lambda item: (item.date_inscription, item.id_inscription),
            reverse=True,
        )

    async def get_active(self, evenement_id: int, user_id: int) -> InscriptionRead | None:
        return next(
            (
                item
                for item in self._items.values()
                if item.id_evenement == evenement_id
                and item.id_utilisateur == user_id
                and item.statut_inscription in ACTIVE_STATUSES
            ),
            None,
        )

    async def count_active(self, evenement_ids: list[int]) -> dict[int, int]:
        wanted = set(evenement_ids)
        counts = dict.fromkeys(wanted, 0)
        for item in self._items.values():
            if item.id_evenement in wanted and item.statut_inscription in ACTIVE_STATUSES:
                counts[item.id_evenement] += 1
        return counts

    async def create(self, evenement_id: int, user_id: int) -> InscriptionRead:
        inscription_id = self._next_id
        self._next_id += 1
        record = InscriptionRead(
            id_inscription=inscription_id,
            id_evenement=evenement_id,
            id_utilisateur=user_id,
            date_inscription=datetime.now(),
            statut_inscription=StatutInscription.CONFIRMEE,
        )
        self._items[inscription_id] = record
        return record

    async def update_status(
        self,
        inscription_id: int,
        statut: StatutInscription,
    ) -> InscriptionRead | None:
        existing = self._items.get(inscription_id)
        if existing is None:
            return None
        updated = existing.model_copy(update={"statut_inscription": statut})
        self._items[inscription_id] = updated
        return updated

    async def delete_by_evenement(self, evenement_id: int) -> int:
        matching = [key for key, item in self._items.items() if item.id_evenement == evenement_id]
        for key in matching:
            del self._items[key]
        return len(matching)


_global_inscription_repo = InMemoryInscriptionRepository()


def get_inscription_repository() -> IInscriptionRepository:
    if settings.DATABASE_HOST:
        return MySQLInscriptionRepository(connection_factory=open_mysql_connection)
    return _global_inscription_repo
