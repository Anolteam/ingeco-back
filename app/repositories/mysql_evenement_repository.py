from collections.abc import Callable
from typing import Any

from app.repositories.evenement_repository import (
    IEvenementRepository,
    build_evenement_read,
    merge_evenement_update,
)
from app.repositories.mysql_base import MySQLRepositoryBase, parse_naive_datetime
from app.schemas.evenement import (
    EvenementCreate,
    EvenementRead,
    EvenementUpdate,
    FormatEvenement,
    PublicCible,
    TypeEvenement,
)

_EVENEMENT_COLUMNS = (
    "id_evenement",
    "titre",
    "description",
    "type_evenement",
    "date_debut",
    "date_fin",
    "lieu",
    "nb_places_max",
    "public_cible",
)

_SELECT_EVENEMENT_SQL = (
    "SELECT id_evenement, titre, description, type_evenement, date_debut, date_fin, "
    "lieu, nb_places_max, public_cible FROM EVENEMENT_AGENDA"
)

# Values produced by ingeco-db/generate_dataset.py, mapped onto the API categories/formats.
_LEGACY_TYPES: dict[str, tuple[TypeEvenement, FormatEvenement]] = {
    "forum_emploi": (TypeEvenement.EMPLOI, FormatEvenement.FORUM),
    "atelier_cv": (TypeEvenement.EMPLOI, FormatEvenement.ATELIER),
    "masterclass_entrepreneuriat": (TypeEvenement.ENTREPRENEURIAT, FormatEvenement.MASTERCLASS),
    "reunion_information": (TypeEvenement.FORMATION, FormatEvenement.REUNION_INFORMATION),
    "session_numerique": (TypeEvenement.NUMERIQUE, FormatEvenement.ATELIER),
}

# Columns absent from EVENEMENT_AGENDA are kept in a process-level meta store,
# following the same approach as MySQLOfferRepository.
_META_FIELDS = ("format_evenement", "informations_acces", "intervenants", "created_by")


def _parse_type(raw: Any) -> tuple[TypeEvenement, FormatEvenement]:
    value = str(raw or "")
    if value in _LEGACY_TYPES:
        return _LEGACY_TYPES[value]
    try:
        return TypeEvenement(value), FormatEvenement.ATELIER
    except ValueError:
        return TypeEvenement.EMPLOI, FormatEvenement.AUTRE


def _parse_public(raw: Any) -> PublicCible:
    try:
        return PublicCible(str(raw or PublicCible.TOUS.value))
    except ValueError:
        return PublicCible.TOUS


class MySQLEvenementRepository(MySQLRepositoryBase, IEvenementRepository):
    """MySQL adapter for IEvenementRepository aligned with EVENEMENT_AGENDA."""

    def __init__(
        self,
        connection_factory: Callable[[], Any],
        meta_store: dict[int, dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(connection_factory)
        self._meta: dict[int, dict[str, Any]] = meta_store if meta_store is not None else {}

    def _row_to_evenement(self, row: Any) -> EvenementRead:
        data = row if isinstance(row, dict) else dict(zip(_EVENEMENT_COLUMNS, row, strict=True))
        evenement_id = int(data["id_evenement"])
        type_evenement, default_format = _parse_type(data.get("type_evenement"))
        meta = self._meta.get(evenement_id, {})
        return EvenementRead(
            id_evenement=evenement_id,
            titre=data["titre"],
            description=data.get("description"),
            type_evenement=type_evenement,
            format_evenement=meta.get("format_evenement", default_format),
            date_debut=parse_naive_datetime(data["date_debut"]),
            date_fin=parse_naive_datetime(data.get("date_fin")),
            lieu=data["lieu"],
            informations_acces=meta.get("informations_acces"),
            intervenants=list(meta.get("intervenants", [])),
            nb_places_max=int(data.get("nb_places_max") or 20),
            public_cible=_parse_public(data.get("public_cible")),
            created_by=meta.get("created_by"),
        )

    @staticmethod
    def _row_params(evenement: EvenementRead) -> tuple[Any, ...]:
        return (
            evenement.titre,
            evenement.description,
            evenement.type_evenement.value,
            evenement.date_debut,
            evenement.date_fin,
            evenement.lieu,
            evenement.nb_places_max,
            evenement.public_cible.value,
        )

    def _remember_meta(self, evenement: EvenementRead) -> None:
        self._meta[evenement.id_evenement] = {
            field: getattr(evenement, field) for field in _META_FIELDS
        }

    async def list_all(self) -> list[EvenementRead]:
        rows = self._run_read(
            f"{_SELECT_EVENEMENT_SQL} ORDER BY date_debut ASC, id_evenement ASC",
            (),
            many=True,
        )
        return [self._row_to_evenement(row) for row in rows]

    async def get_by_id(self, evenement_id: int) -> EvenementRead | None:
        row = self._run_read(
            f"{_SELECT_EVENEMENT_SQL} WHERE id_evenement = %s",
            (evenement_id,),
            many=False,
        )
        return self._row_to_evenement(row) if row is not None else None

    async def create(self, evenement_in: EvenementCreate, created_by: int) -> EvenementRead:
        draft = build_evenement_read(
            evenement_id=0, created_by=created_by, evenement_in=evenement_in
        )

        def _insert(cursor: Any) -> int:
            cursor.execute(
                "INSERT INTO EVENEMENT_AGENDA (titre, description, type_evenement, date_debut, "
                "date_fin, lieu, nb_places_max, public_cible) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                self._row_params(draft),
            )
            return int(cursor.lastrowid)

        created = draft.model_copy(update={"id_evenement": self._run_write(_insert)})
        self._remember_meta(created)
        return created

    async def update(
        self, evenement_id: int, evenement_in: EvenementUpdate
    ) -> EvenementRead | None:
        existing = await self.get_by_id(evenement_id)
        if existing is None:
            return None
        updated = merge_evenement_update(existing, evenement_in)

        def _update(cursor: Any) -> None:
            cursor.execute(
                "UPDATE EVENEMENT_AGENDA SET titre = %s, description = %s, type_evenement = %s, "
                "date_debut = %s, date_fin = %s, lieu = %s, nb_places_max = %s, "
                "public_cible = %s WHERE id_evenement = %s",
                (*self._row_params(updated), evenement_id),
            )

        self._run_write(_update)
        self._remember_meta(updated)
        return updated

    async def delete(self, evenement_id: int) -> bool:
        def _delete(cursor: Any) -> int:
            cursor.execute("DELETE FROM EVENEMENT_AGENDA WHERE id_evenement = %s", (evenement_id,))
            return int(cursor.rowcount)

        deleted = int(self._run_write(_delete)) > 0
        if deleted:
            self._meta.pop(evenement_id, None)
        return deleted
