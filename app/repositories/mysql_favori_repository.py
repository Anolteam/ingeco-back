from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import UTC, date, datetime
from typing import Any

from app.core.exceptions import ConflictException
from app.repositories.favori_repository import IFavoriRepository
from app.schemas.favori import FavoriCreate, FavoriRead, TypeEntiteFavori

_FAVORI_COLUMNS = (
    "id_favori",
    "id_utilisateur",
    "type_entite",
    "id_entite",
    "date_ajout",
)

_SELECT_FAVORI_SQL = (
    "SELECT id_favori, id_utilisateur, type_entite, id_entite, date_ajout FROM FAVORI"
)


def _is_duplicate_favorite_error(exc: Exception) -> bool:
    if getattr(exc, "errno", None) == 1062 or (exc.args and exc.args[0] == 1062):
        return True
    msg = str(exc).lower()
    return "duplicate entry" in msg or "unique constraint" in msg


def _coerce_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=UTC)
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return datetime.now(UTC)


def _row_to_favori(row: Any) -> FavoriRead:
    data = row if isinstance(row, dict) else dict(zip(_FAVORI_COLUMNS, row, strict=True))
    return FavoriRead(
        id_favori=int(data["id_favori"]),
        id_utilisateur=int(data["id_utilisateur"]),
        type_entite=TypeEntiteFavori(data["type_entite"]),
        id_entite=int(data["id_entite"]),
        date_ajout=_coerce_datetime(data.get("date_ajout")),
    )


class MySQLFavoriRepository(IFavoriRepository):
    """MySQL adapter for IFavoriRepository aligned with schema_ingeco_connect.sql FAVORI."""

    def __init__(self, connection_factory: Callable[[], Any]) -> None:
        self._connection_factory = connection_factory

    @contextmanager
    def _db_cursor(self, *, commit: bool) -> Iterator[Any]:
        with closing(self._connection_factory()) as conn, closing(conn.cursor()) as cursor:
            if commit:
                try:
                    yield cursor
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
            else:
                yield cursor

    async def list_by_user(
        self,
        user_id: int,
        type_entite: TypeEntiteFavori | None = None,
    ) -> list[FavoriRead]:
        with self._db_cursor(commit=False) as cursor:
            if type_entite is None:
                cursor.execute(
                    f"{_SELECT_FAVORI_SQL} WHERE id_utilisateur = %s "
                    "ORDER BY date_ajout DESC, id_favori DESC",
                    (user_id,),
                )
            else:
                cursor.execute(
                    f"{_SELECT_FAVORI_SQL} WHERE id_utilisateur = %s AND type_entite = %s "
                    "ORDER BY date_ajout DESC, id_favori DESC",
                    (user_id, type_entite.value),
                )
            return [_row_to_favori(row) for row in cursor.fetchall()]

    async def get_by_id(self, favori_id: int) -> FavoriRead | None:
        with self._db_cursor(commit=False) as cursor:
            cursor.execute(f"{_SELECT_FAVORI_SQL} WHERE id_favori = %s", (favori_id,))
            row = cursor.fetchone()
            return _row_to_favori(row) if row is not None else None

    async def exists(
        self,
        user_id: int,
        type_entite: TypeEntiteFavori,
        id_entite: int,
    ) -> bool:
        with self._db_cursor(commit=False) as cursor:
            cursor.execute(
                "SELECT 1 FROM FAVORI "
                "WHERE id_utilisateur = %s AND type_entite = %s AND id_entite = %s LIMIT 1",
                (user_id, type_entite.value, id_entite),
            )
            return cursor.fetchone() is not None

    async def create(self, user_id: int, favori_in: FavoriCreate) -> FavoriRead:
        now = datetime.now(UTC)
        try:
            with self._db_cursor(commit=True) as cursor:
                cursor.execute(
                    "SELECT 1 FROM FAVORI "
                    "WHERE id_utilisateur = %s AND type_entite = %s AND id_entite = %s LIMIT 1",
                    (user_id, favori_in.type_entite.value, favori_in.id_entite),
                )
                if cursor.fetchone() is not None:
                    raise ConflictException("Favorite already exists")

                cursor.execute(
                    "INSERT INTO FAVORI (id_utilisateur, type_entite, id_entite, date_ajout) "
                    "VALUES (%s, %s, %s, %s)",
                    (user_id, favori_in.type_entite.value, favori_in.id_entite, now),
                )
                favori_id = int(cursor.lastrowid)
        except ConflictException:
            raise
        except Exception as exc:
            if _is_duplicate_favorite_error(exc):
                raise ConflictException("Favorite already exists") from exc
            raise

        return FavoriRead(
            id_favori=favori_id,
            id_utilisateur=user_id,
            type_entite=favori_in.type_entite,
            id_entite=favori_in.id_entite,
            date_ajout=now,
        )

    async def delete(self, favori_id: int) -> bool:
        with self._db_cursor(commit=True) as cursor:
            cursor.execute("DELETE FROM FAVORI WHERE id_favori = %s", (favori_id,))
            return bool(cursor.rowcount > 0)

    async def delete_by_user(self, user_id: int) -> int:
        with self._db_cursor(commit=True) as cursor:
            cursor.execute("DELETE FROM FAVORI WHERE id_utilisateur = %s", (user_id,))
            return int(cursor.rowcount)
