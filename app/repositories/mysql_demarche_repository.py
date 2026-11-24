from collections.abc import Callable
from contextlib import closing
from datetime import UTC, date, datetime
from typing import Any

from app.repositories.demarche_repository import IDemarcheRepository, build_demarche_read
from app.schemas.demarche import DemarcheCreate, DemarcheRead, StatutDemarche, TypeDemarche

_DEMARCHE_COLUMNS = (
    "id_demarche",
    "id_utilisateur",
    "type_demarche",
    "reference_id",
    "statut_demarche",
    "date_mise_a_jour",
)

_SELECT_DEMARCHE_SQL = (
    "SELECT id_demarche, id_utilisateur, type_demarche, "
    "reference_id, statut_demarche, date_mise_a_jour "
    "FROM HISTORIQUE_DEMARCHE"
)


def _parse_timestamp(raw: Any) -> datetime:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=UTC)
    if isinstance(raw, str):
        dt = datetime.fromisoformat(raw)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    if isinstance(raw, date):
        return datetime(raw.year, raw.month, raw.day, tzinfo=UTC)
    return datetime.now(UTC)


def _row_to_demarche(row: Any) -> DemarcheRead:
    data = row if isinstance(row, dict) else dict(zip(_DEMARCHE_COLUMNS, row, strict=True))
    raw_ref = data.get("reference_id")
    return DemarcheRead(
        id_demarche=int(data["id_demarche"]),
        id_utilisateur=int(data["id_utilisateur"]),
        type_demarche=TypeDemarche(data["type_demarche"]),
        reference_id=int(raw_ref) if raw_ref is not None else None,
        statut_demarche=StatutDemarche(data["statut_demarche"]),
        date_mise_a_jour=_parse_timestamp(data.get("date_mise_a_jour")),
    )


class MySQLDemarcheRepository(IDemarcheRepository):
    """MySQL adapter for IDemarcheRepository aligned with HISTORIQUE_DEMARCHE."""

    def __init__(self, connection_factory: Callable[[], Any]) -> None:
        self._connection_factory = connection_factory

    def _run_read(self, query: str, params: tuple[Any, ...], *, many: bool) -> Any:
        with closing(self._connection_factory()) as conn, closing(conn.cursor()) as cursor:
            cursor.execute(query, params)
            return cursor.fetchall() if many else cursor.fetchone()

    def _run_write(self, action: Callable[[Any], Any]) -> Any:
        conn = self._connection_factory()
        try:
            with closing(conn.cursor()) as cursor:
                result = action(cursor)
            conn.commit()
            return result
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    async def list_by_user(
        self,
        user_id: int,
        type_demarche: TypeDemarche | None = None,
        statut_demarche: StatutDemarche | None = None,
    ) -> list[DemarcheRead]:
        clauses = ["id_utilisateur = %s"]
        params: list[Any] = [user_id]
        if type_demarche is not None:
            clauses.append("type_demarche = %s")
            params.append(type_demarche.value)
        if statut_demarche is not None:
            clauses.append("statut_demarche = %s")
            params.append(statut_demarche.value)
        query = (
            f"{_SELECT_DEMARCHE_SQL} WHERE {' AND '.join(clauses)} "
            "ORDER BY date_mise_a_jour DESC, id_demarche DESC"
        )
        rows = self._run_read(query, tuple(params), many=True)
        return [_row_to_demarche(row) for row in rows]

    async def get_by_id(self, demarche_id: int) -> DemarcheRead | None:
        row = self._run_read(
            f"{_SELECT_DEMARCHE_SQL} WHERE id_demarche = %s",
            (demarche_id,),
            many=False,
        )
        return _row_to_demarche(row) if row is not None else None

    async def create(self, user_id: int, demarche_in: DemarcheCreate) -> DemarcheRead:
        now = datetime.now(UTC)

        def _insert(cursor: Any) -> int:
            cursor.execute(
                "INSERT INTO HISTORIQUE_DEMARCHE "
                "(id_utilisateur, type_demarche, reference_id, statut_demarche, date_mise_a_jour) "
                "VALUES (%s, %s, %s, %s, %s)",
                (
                    user_id,
                    demarche_in.type_demarche.value,
                    demarche_in.reference_id,
                    StatutDemarche.EN_ATTENTE.value,
                    now,
                ),
            )
            return int(cursor.lastrowid)

        demarche_id = self._run_write(_insert)
        return build_demarche_read(
            demarche_id=demarche_id,
            user_id=user_id,
            demarche_in=demarche_in,
            updated_at=now,
        )

    async def update_status(
        self,
        demarche_id: int,
        statut_demarche: StatutDemarche,
    ) -> DemarcheRead | None:
        existing = await self.get_by_id(demarche_id)
        if existing is None:
            return None

        now = datetime.now(UTC)

        def _update(cursor: Any) -> None:
            cursor.execute(
                "UPDATE HISTORIQUE_DEMARCHE "
                "SET statut_demarche = %s, date_mise_a_jour = %s "
                "WHERE id_demarche = %s",
                (statut_demarche.value, now, demarche_id),
            )

        self._run_write(_update)
        return existing.model_copy(
            update={"statut_demarche": statut_demarche, "date_mise_a_jour": now}
        )

    async def delete_by_user(self, user_id: int) -> int:
        def _delete(cursor: Any) -> int:
            cursor.execute(
                "DELETE FROM HISTORIQUE_DEMARCHE WHERE id_utilisateur = %s",
                (user_id,),
            )
            return int(cursor.rowcount)

        return int(self._run_write(_delete))
