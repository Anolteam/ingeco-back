from datetime import datetime
from typing import Any

from app.repositories.inscription_repository import ACTIVE_STATUSES, IInscriptionRepository
from app.repositories.mysql_base import MySQLRepositoryBase, parse_naive_datetime
from app.schemas.evenement import InscriptionRead, StatutInscription

_INSCRIPTION_COLUMNS = (
    "id_inscription",
    "id_evenement",
    "id_utilisateur",
    "date_inscription",
    "statut_inscription",
)

_SELECT_INSCRIPTION_SQL = (
    "SELECT id_inscription, id_evenement, id_utilisateur, date_inscription, statut_inscription "
    "FROM INSCRIPTION_EVENEMENT"
)

_ACTIVE_VALUES = tuple(sorted(status.value for status in ACTIVE_STATUSES))


def _row_to_inscription(row: Any) -> InscriptionRead:
    data = row if isinstance(row, dict) else dict(zip(_INSCRIPTION_COLUMNS, row, strict=True))
    return InscriptionRead(
        id_inscription=int(data["id_inscription"]),
        id_evenement=int(data["id_evenement"]),
        id_utilisateur=int(data["id_utilisateur"]),
        date_inscription=parse_naive_datetime(data.get("date_inscription")) or datetime.now(),
        statut_inscription=StatutInscription(data["statut_inscription"]),
    )


class MySQLInscriptionRepository(MySQLRepositoryBase, IInscriptionRepository):
    """MySQL adapter for IInscriptionRepository aligned with INSCRIPTION_EVENEMENT."""

    async def list_by_user(self, user_id: int) -> list[InscriptionRead]:
        rows = self._run_read(
            f"{_SELECT_INSCRIPTION_SQL} WHERE id_utilisateur = %s "
            "ORDER BY date_inscription DESC, id_inscription DESC",
            (user_id,),
            many=True,
        )
        return [_row_to_inscription(row) for row in rows]

    async def get_active(self, evenement_id: int, user_id: int) -> InscriptionRead | None:
        row = self._run_read(
            f"{_SELECT_INSCRIPTION_SQL} WHERE id_evenement = %s AND id_utilisateur = %s "
            "AND statut_inscription IN (%s, %s) ORDER BY id_inscription DESC LIMIT 1",
            (evenement_id, user_id, *_ACTIVE_VALUES),
            many=False,
        )
        return _row_to_inscription(row) if row is not None else None

    async def count_active(self, evenement_ids: list[int]) -> dict[int, int]:
        counts = dict.fromkeys(evenement_ids, 0)
        if not evenement_ids:
            return counts
        placeholders = ", ".join(["%s"] * len(evenement_ids))
        query = (
            "SELECT id_evenement, COUNT(*) FROM INSCRIPTION_EVENEMENT "  # noqa: S608
            f"WHERE id_evenement IN ({placeholders}) AND statut_inscription IN (%s, %s) "
            "GROUP BY id_evenement"
        )
        rows = self._run_read(query, (*evenement_ids, *_ACTIVE_VALUES), many=True)
        for row in rows:
            values = list(row.values()) if isinstance(row, dict) else list(row)
            counts[int(values[0])] = int(values[1])
        return counts

    async def create(self, evenement_id: int, user_id: int) -> InscriptionRead:
        now = datetime.now().replace(microsecond=0)

        def _insert(cursor: Any) -> int:
            cursor.execute(
                "INSERT INTO INSCRIPTION_EVENEMENT "
                "(id_evenement, id_utilisateur, date_inscription, statut_inscription) "
                "VALUES (%s, %s, %s, %s)",
                (evenement_id, user_id, now, StatutInscription.CONFIRMEE.value),
            )
            return int(cursor.lastrowid)

        return InscriptionRead(
            id_inscription=self._run_write(_insert),
            id_evenement=evenement_id,
            id_utilisateur=user_id,
            date_inscription=now,
            statut_inscription=StatutInscription.CONFIRMEE,
        )

    async def update_status(
        self,
        inscription_id: int,
        statut: StatutInscription,
    ) -> InscriptionRead | None:
        row = self._run_read(
            f"{_SELECT_INSCRIPTION_SQL} WHERE id_inscription = %s",
            (inscription_id,),
            many=False,
        )
        if row is None:
            return None

        def _update(cursor: Any) -> None:
            cursor.execute(
                "UPDATE INSCRIPTION_EVENEMENT SET statut_inscription = %s "
                "WHERE id_inscription = %s",
                (statut.value, inscription_id),
            )

        self._run_write(_update)
        return _row_to_inscription(row).model_copy(update={"statut_inscription": statut})

    async def delete_by_evenement(self, evenement_id: int) -> int:
        def _delete(cursor: Any) -> int:
            cursor.execute(
                "DELETE FROM INSCRIPTION_EVENEMENT WHERE id_evenement = %s",
                (evenement_id,),
            )
            return int(cursor.rowcount)

        return int(self._run_write(_delete))
