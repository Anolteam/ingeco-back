from collections.abc import Callable
from datetime import datetime
from typing import Any

from app.repositories.actualite_repository import (
    IActualiteRepository,
    build_actualite_read,
    merge_actualite_update,
)
from app.repositories.mysql_base import MySQLRepositoryBase, parse_naive_datetime
from app.schemas.actualite import (
    ActualiteCreate,
    ActualiteRead,
    ActualiteUpdate,
    CategorieActualite,
)

_ACTUALITE_COLUMNS = (
    "id_actualite",
    "titre",
    "contenu",
    "categorie",
    "image_url",
    "date_publication",
)

_SELECT_ACTUALITE_SQL = (
    "SELECT id_actualite, titre, contenu, categorie, image_url, date_publication FROM ACTUALITE"
)

# Thematic values produced by ingeco-db/generate_dataset.py.
_LEGACY_CATEGORIES = {"emploi": CategorieActualite.ALERTE_RECRUTEMENT}

# Columns absent from ACTUALITE are kept in a process-level meta store.
_META_FIELDS = ("source", "created_by")


def _parse_categorie(raw: Any) -> CategorieActualite:
    value = str(raw or "")
    if value in _LEGACY_CATEGORIES:
        return _LEGACY_CATEGORIES[value]
    try:
        return CategorieActualite(value)
    except ValueError:
        return CategorieActualite.ARTICLE


class MySQLActualiteRepository(MySQLRepositoryBase, IActualiteRepository):
    """MySQL adapter for IActualiteRepository aligned with ACTUALITE."""

    def __init__(
        self,
        connection_factory: Callable[[], Any],
        meta_store: dict[int, dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(connection_factory)
        self._meta: dict[int, dict[str, Any]] = meta_store if meta_store is not None else {}

    def _row_to_actualite(self, row: Any) -> ActualiteRead:
        data = row if isinstance(row, dict) else dict(zip(_ACTUALITE_COLUMNS, row, strict=True))
        actualite_id = int(data["id_actualite"])
        meta = self._meta.get(actualite_id, {})
        return ActualiteRead(
            id_actualite=actualite_id,
            titre=data["titre"],
            contenu=data["contenu"],
            categorie=_parse_categorie(data.get("categorie")),
            image_url=data.get("image_url"),
            source=meta.get("source"),
            created_by=meta.get("created_by"),
            date_publication=parse_naive_datetime(data.get("date_publication")) or datetime.now(),
        )

    def _remember_meta(self, actualite: ActualiteRead) -> None:
        self._meta[actualite.id_actualite] = {
            field: getattr(actualite, field) for field in _META_FIELDS
        }

    async def list_all(self) -> list[ActualiteRead]:
        rows = self._run_read(
            f"{_SELECT_ACTUALITE_SQL} ORDER BY date_publication DESC, id_actualite DESC",
            (),
            many=True,
        )
        return [self._row_to_actualite(row) for row in rows]

    async def get_by_id(self, actualite_id: int) -> ActualiteRead | None:
        row = self._run_read(
            f"{_SELECT_ACTUALITE_SQL} WHERE id_actualite = %s",
            (actualite_id,),
            many=False,
        )
        return self._row_to_actualite(row) if row is not None else None

    async def create(self, actualite_in: ActualiteCreate, created_by: int) -> ActualiteRead:
        now = datetime.now().replace(microsecond=0)

        def _insert(cursor: Any) -> int:
            cursor.execute(
                "INSERT INTO ACTUALITE (titre, contenu, categorie, image_url, date_publication) "
                "VALUES (%s, %s, %s, %s, %s)",
                (
                    actualite_in.titre,
                    actualite_in.contenu,
                    actualite_in.categorie.value,
                    actualite_in.image_url,
                    now,
                ),
            )
            return int(cursor.lastrowid)

        created = build_actualite_read(
            actualite_id=self._run_write(_insert),
            created_by=created_by,
            actualite_in=actualite_in,
            published_at=now,
        )
        self._remember_meta(created)
        return created

    async def update(
        self, actualite_id: int, actualite_in: ActualiteUpdate
    ) -> ActualiteRead | None:
        existing = await self.get_by_id(actualite_id)
        if existing is None:
            return None
        updated = merge_actualite_update(existing, actualite_in)

        def _update(cursor: Any) -> None:
            cursor.execute(
                "UPDATE ACTUALITE SET titre = %s, contenu = %s, categorie = %s, image_url = %s "
                "WHERE id_actualite = %s",
                (
                    updated.titre,
                    updated.contenu,
                    updated.categorie.value,
                    updated.image_url,
                    actualite_id,
                ),
            )

        self._run_write(_update)
        self._remember_meta(updated)
        return updated

    async def delete(self, actualite_id: int) -> bool:
        def _delete(cursor: Any) -> int:
            cursor.execute("DELETE FROM ACTUALITE WHERE id_actualite = %s", (actualite_id,))
            return int(cursor.rowcount)

        deleted = int(self._run_write(_delete)) > 0
        if deleted:
            self._meta.pop(actualite_id, None)
        return deleted
