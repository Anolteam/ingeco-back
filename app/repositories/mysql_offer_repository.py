from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

from app.repositories.mysql_user_repository import open_mysql_connection
from app.repositories.offer_repository import IOfferRepository, build_offer_read
from app.schemas.offer import OfferCreate, OfferRead, OfferUpdate, StatutOffre, TypeContrat

__all__ = ["MySQLOfferRepository", "open_mysql_connection"]

_OFFER_COLUMNS = (
    "id_offre",
    "intitule_poste",
    "description",
    "salaire",
    "niveau_etude_requis",
    "type_contrat",
    "localisation",
    "date_publication",
    "date_fermeture_candidature",
    "nom_entreprise",
    "contact_recruteur",
)

_SELECT_OFFERS_SQL = (
    "SELECT "
    "id_offre, intitule_poste, description, salaire, niveau_etude_requis, "
    "type_contrat, localisation, date_publication, date_fermeture_candidature, "
    "nom_entreprise, contact_recruteur "
    "FROM OFFRE_EMPLOI"
)


def _parse_date(value: Any, default_today: bool = False) -> date | None:
    match value:
        case datetime():
            return value.date()
        case date():
            return value
        case str():
            return date.fromisoformat(value)
        case _:
            return datetime.now(UTC).date() if default_today else None


class MySQLOfferRepository(IOfferRepository):
    """MySQL adapter for IOfferRepository aligned with db/init.sql OFFRE_EMPLOI."""

    def __init__(
        self,
        connection_factory: Callable[[], Any],
        meta_store: dict[int, dict[str, Any]] | None = None,
    ) -> None:
        self._connection_factory = connection_factory
        self._meta: dict[int, dict[str, Any]] = meta_store if meta_store is not None else {}

    def _row_to_offer(self, row: Any) -> OfferRead:
        data = row if isinstance(row, dict) else dict(zip(_OFFER_COLUMNS, row, strict=True))
        offer_id = int(data["id_offre"])
        meta = self._meta.get(offer_id, {})
        type_contrat = TypeContrat(data["type_contrat"])
        niveau_etude = data.get("niveau_etude_requis")
        default_tags = [item for item in (type_contrat.value, niveau_etude) if item]
        pub_date = _parse_date(data.get("date_publication"), default_today=True)
        assert pub_date is not None  # noqa: S101 - guaranteed by default_today=True

        return OfferRead(
            id_offre=offer_id,
            created_by=meta.get("created_by"),
            intitule_poste=data["intitule_poste"],
            description=data["description"],
            type_contrat=type_contrat,
            nom_entreprise=data["nom_entreprise"],
            localisation=data["localisation"],
            salaire=data.get("salaire"),
            niveau_etude_requis=niveau_etude,
            contact_recruteur=data.get("contact_recruteur"),
            date_publication=pub_date,
            date_fermeture_candidature=_parse_date(data.get("date_fermeture_candidature")),
            statut=meta.get("statut", StatutOffre.ACTIVE),
            tags=list(meta.get("tags", default_tags)),
            updated_at=meta.get("updated_at", datetime.now(UTC)),
        )

    async def list_all(self) -> list[OfferRead]:
        conn = self._connection_factory()
        cursor = conn.cursor()
        try:
            cursor.execute(f"{_SELECT_OFFERS_SQL} ORDER BY id_offre DESC")
            return [self._row_to_offer(row) for row in cursor.fetchall()]
        finally:
            cursor.close()
            conn.close()

    async def get_by_id(self, offer_id: int) -> OfferRead | None:
        conn = self._connection_factory()
        cursor = conn.cursor()
        try:
            cursor.execute(f"{_SELECT_OFFERS_SQL} WHERE id_offre = %s", (offer_id,))
            row = cursor.fetchone()
            return self._row_to_offer(row) if row is not None else None
        finally:
            cursor.close()
            conn.close()

    async def create(self, offer_in: OfferCreate, created_by: int) -> OfferRead:
        conn = self._connection_factory()
        cursor = conn.cursor()
        now = datetime.now(UTC)
        today = now.date()
        try:
            cursor.execute(
                "INSERT INTO OFFRE_EMPLOI ("
                "intitule_poste, description, salaire, niveau_etude_requis, "
                "type_contrat, localisation, date_publication, "
                "date_fermeture_candidature, nom_entreprise, contact_recruteur"
                ") VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    offer_in.intitule_poste,
                    offer_in.description,
                    offer_in.salaire,
                    offer_in.niveau_etude_requis,
                    offer_in.type_contrat.value,
                    offer_in.localisation,
                    today,
                    offer_in.date_fermeture_candidature,
                    offer_in.nom_entreprise,
                    offer_in.contact_recruteur,
                ),
            )
            offer_id = int(cursor.lastrowid)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()
            conn.close()

        self._meta[offer_id] = {
            "created_by": created_by,
            "statut": offer_in.statut,
            "tags": list(offer_in.tags),
            "updated_at": now,
        }
        return build_offer_read(
            offer_id=offer_id,
            created_by=created_by,
            offer_in=offer_in,
            pub_date=today,
            updated_at=now,
        )

    async def update(self, offer_id: int, offer_in: OfferUpdate) -> OfferRead | None:
        existing = await self.get_by_id(offer_id)
        if existing is None:
            return None

        update_data = offer_in.model_dump(exclude_unset=True)
        now = datetime.now(UTC)
        merged = existing.model_copy(update={**update_data, "updated_at": now})

        conn = self._connection_factory()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "UPDATE OFFRE_EMPLOI SET "
                "intitule_poste = %s, description = %s, salaire = %s, "
                "niveau_etude_requis = %s, type_contrat = %s, localisation = %s, "
                "date_fermeture_candidature = %s, nom_entreprise = %s, contact_recruteur = %s "
                "WHERE id_offre = %s",
                (
                    merged.intitule_poste,
                    merged.description,
                    merged.salaire,
                    merged.niveau_etude_requis,
                    merged.type_contrat.value,
                    merged.localisation,
                    merged.date_fermeture_candidature,
                    merged.nom_entreprise,
                    merged.contact_recruteur,
                    offer_id,
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()
            conn.close()

        self._meta[offer_id] = {
            "created_by": merged.created_by,
            "statut": merged.statut,
            "tags": list(merged.tags),
            "updated_at": now,
        }
        return merged

    async def delete(self, offer_id: int) -> bool:
        conn = self._connection_factory()
        cursor = conn.cursor()
        try:
            cursor.execute("DELETE FROM OFFRE_EMPLOI WHERE id_offre = %s", (offer_id,))
            deleted = cursor.rowcount > 0
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()
            conn.close()

        if deleted:
            self._meta.pop(offer_id, None)
        return deleted
