from datetime import datetime, timedelta
from typing import Any

from app.core.config import settings
from app.repositories.actualite_repository import (
    IActualiteRepository,
    build_actualite_read,
    merge_actualite_update,
)
from app.repositories.mysql_actualite_repository import MySQLActualiteRepository
from app.repositories.mysql_user_repository import open_mysql_connection
from app.schemas.actualite import (
    ActualiteCreate,
    ActualiteRead,
    ActualiteUpdate,
    CategorieActualite,
)


def _seed_articles() -> list[tuple[ActualiteCreate, int]]:
    """Seed articles with their age in days."""
    return [
        (
            ActualiteCreate(
                titre="La logistique recrute à Saint-Denis",
                contenu=(
                    "Plusieurs entrepôts recrutent des préparateurs de commandes. "
                    "Pas besoin de diplôme. Une formation est proposée au début du contrat. "
                    "Consultez les offres dans l'espace Emploi."
                ),
                categorie=CategorieActualite.ALERTE_RECRUTEMENT,
                source="INGECO TERRITOIRES",
            ),
            0,
        ),
        (
            ActualiteCreate(
                titre="Nouveau : des ateliers numériques chaque mercredi",
                contenu=(
                    "L'espace numérique d'Aubervilliers ouvre des ateliers gratuits le mercredi "
                    "matin. Vous apprenez à utiliser un ordinateur, envoyer un email et faire "
                    "vos démarches en ligne."
                ),
                categorie=CategorieActualite.ARTICLE,
                source="INGECO TERRITOIRES",
            ),
            2,
        ),
        (
            ActualiteCreate(
                titre="Navigo Solidarité : ce qui change",
                contenu=(
                    "Île-de-France Mobilités simplifie la demande de forfait Navigo Solidarité. "
                    "La demande se fait en ligne en quelques minutes."
                ),
                categorie=CategorieActualite.NOUVEAUTE_PARTENAIRE,
                source="Île-de-France Mobilités",
            ),
            5,
        ),
        (
            ActualiteCreate(
                titre="Mission Locale : permanences dans les quartiers",
                contenu=(
                    "Des conseillers de la Mission Locale viennent dans les maisons de quartier "
                    "pour aider les 16-25 ans : emploi, formation, logement."
                ),
                categorie=CategorieActualite.NOUVEAUTE_PARTENAIRE,
                source="Mission Locale",
            ),
            9,
        ),
    ]


class InMemoryActualiteRepository(IActualiteRepository):
    """In-memory news store implementing IActualiteRepository."""

    def __init__(self, *, seed: bool = True) -> None:
        self._items: dict[int, ActualiteRead] = {}
        self._next_id: int = 1
        if seed:
            now = datetime.now().replace(microsecond=0)
            for actualite_in, age_days in _seed_articles():
                self._store(actualite_in, 1, now - timedelta(days=age_days))

    def _store(
        self,
        actualite_in: ActualiteCreate,
        created_by: int | None,
        published_at: datetime,
    ) -> ActualiteRead:
        actualite_id = self._next_id
        self._next_id += 1
        record = build_actualite_read(
            actualite_id=actualite_id,
            created_by=created_by,
            actualite_in=actualite_in,
            published_at=published_at,
        )
        self._items[actualite_id] = record
        return record

    async def list_all(self) -> list[ActualiteRead]:
        return sorted(
            self._items.values(),
            key=lambda a: (a.date_publication, a.id_actualite),
            reverse=True,
        )

    async def get_by_id(self, actualite_id: int) -> ActualiteRead | None:
        return self._items.get(actualite_id)

    async def create(self, actualite_in: ActualiteCreate, created_by: int) -> ActualiteRead:
        return self._store(actualite_in, created_by, datetime.now())

    async def update(
        self, actualite_id: int, actualite_in: ActualiteUpdate
    ) -> ActualiteRead | None:
        existing = self._items.get(actualite_id)
        if existing is None:
            return None
        updated = merge_actualite_update(existing, actualite_in)
        self._items[actualite_id] = updated
        return updated

    async def delete(self, actualite_id: int) -> bool:
        return self._items.pop(actualite_id, None) is not None


_global_actualite_repo = InMemoryActualiteRepository()
_global_mysql_actualite_meta: dict[int, dict[str, Any]] = {}


def get_actualite_repository() -> IActualiteRepository:
    if settings.DATABASE_HOST:
        return MySQLActualiteRepository(
            connection_factory=open_mysql_connection,
            meta_store=_global_mysql_actualite_meta,
        )
    return _global_actualite_repo
