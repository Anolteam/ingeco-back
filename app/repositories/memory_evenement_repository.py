from datetime import datetime, time, timedelta
from typing import Any

from app.core.config import settings
from app.repositories.evenement_repository import (
    IEvenementRepository,
    build_evenement_read,
    merge_evenement_update,
)
from app.repositories.mysql_evenement_repository import MySQLEvenementRepository
from app.repositories.mysql_user_repository import open_mysql_connection
from app.schemas.evenement import (
    EvenementCreate,
    EvenementRead,
    EvenementUpdate,
    FormatEvenement,
    PublicCible,
    TypeEvenement,
)


def _at(days: int, hour: int, minute: int = 0) -> datetime:
    """Seed helper: a datetime `days` from today at the given local time."""
    return datetime.combine(datetime.now().date() + timedelta(days=days), time(hour, minute))


def _seed_events() -> list[EvenementCreate]:
    return [
        EvenementCreate(
            titre="Atelier CV minute",
            description=(
                "Venez avec votre CV : un conseiller vous aide à l'améliorer en 15 minutes."
            ),
            type_evenement=TypeEvenement.EMPLOI,
            format_evenement=FormatEvenement.ATELIER,
            date_debut=_at(2, 14),
            date_fin=_at(2, 17),
            lieu="Maison de Quartier, 12 rue de la République, 93200 Saint-Denis",
            informations_acces="Métro 13 Basilique de Saint-Denis. Accès en fauteuil roulant.",
            intervenants=["Équipe emploi INGECO"],
            nb_places_max=15,
            public_cible=PublicCible.TOUS,
        ),
        EvenementCreate(
            titre="Forum de l'alternance du 93",
            description=(
                "Rencontrez des entreprises qui recrutent en alternance. Apportez plusieurs CV."
            ),
            type_evenement=TypeEvenement.EMPLOI,
            format_evenement=FormatEvenement.FORUM,
            date_debut=_at(5, 9, 30),
            date_fin=_at(5, 16),
            lieu="Hôtel du Département, 93000 Bobigny",
            informations_acces=(
                "Tramway T1 Hôtel de Ville de Bobigny. Entrée libre sur inscription."
            ),
            intervenants=["France Travail", "Mission Locale", "Entreprises partenaires"],
            nb_places_max=200,
            public_cible=PublicCible.JEUNES,
        ),
        EvenementCreate(
            titre="Masterclass : créer sa micro-entreprise",
            description=(
                "Les étapes clés pour lancer son activité : statut, prix, premiers clients."
            ),
            type_evenement=TypeEvenement.ENTREPRENEURIAT,
            format_evenement=FormatEvenement.MASTERCLASS,
            date_debut=_at(8, 18),
            date_fin=_at(8, 20),
            lieu="Tiers-lieu La Fabrique, 93100 Montreuil",
            informations_acces="Métro 9 Mairie de Montreuil, puis 5 minutes à pied.",
            intervenants=["Adie", "BGE Parif"],
            nb_places_max=30,
            public_cible=PublicCible.PORTEURS_PROJETS,
        ),
        EvenementCreate(
            titre="Initiation à l'IA pour chercher un emploi",
            description="Découvrir les outils d'IA pour écrire une lettre de motivation.",
            type_evenement=TypeEvenement.NUMERIQUE,
            format_evenement=FormatEvenement.ATELIER,
            date_debut=_at(10, 10),
            date_fin=_at(10, 12),
            lieu="Espace numérique INGECO, 93300 Aubervilliers",
            informations_acces="Postes informatiques fournis. Venir avec une adresse email.",
            intervenants=["Médiateur numérique INGECO"],
            nb_places_max=12,
            public_cible=PublicCible.ADULTES_INSERTION,
        ),
        EvenementCreate(
            titre="Réunion d'information : formations soft skills",
            description="Présentation des modules courts : communication, travail en équipe.",
            type_evenement=TypeEvenement.FORMATION,
            format_evenement=FormatEvenement.REUNION_INFORMATION,
            date_debut=_at(12, 14),
            date_fin=_at(12, 15, 30),
            lieu="Centre de formation Potentiel Réussite, 93140 Bondy",
            informations_acces="RER E Bondy. Salle au rez-de-chaussée.",
            intervenants=["Équipe pédagogique"],
            nb_places_max=25,
            public_cible=PublicCible.ADULTES_INSERTION,
        ),
        EvenementCreate(
            titre="Soirée ciné-débat jeunesse",
            description="Projection d'un court-métrage puis échange sur l'engagement des jeunes.",
            type_evenement=TypeEvenement.CULTURE,
            format_evenement=FormatEvenement.AUTRE,
            date_debut=_at(15, 19),
            date_fin=_at(15, 21, 30),
            lieu="Cinéma L'Écran, 93200 Saint-Denis",
            informations_acces="Gratuit pour les 16-25 ans.",
            intervenants=["Point Information Jeunesse"],
            nb_places_max=80,
            public_cible=PublicCible.JEUNES,
        ),
        EvenementCreate(
            titre="Info Erasmus+ et Corps européen de solidarité",
            description="Partir à l'étranger pour se former ou faire du volontariat.",
            type_evenement=TypeEvenement.JEUNESSE,
            format_evenement=FormatEvenement.REUNION_INFORMATION,
            date_debut=_at(20, 15),
            date_fin=_at(20, 17),
            lieu="Bureau Information Jeunesse, 93600 Aulnay-sous-Bois",
            informations_acces="RER B Aulnay-sous-Bois.",
            intervenants=["BIJ Aulnay", "Agence Erasmus+"],
            nb_places_max=40,
            public_cible=PublicCible.JEUNES,
        ),
    ]


class InMemoryEvenementRepository(IEvenementRepository):
    """In-memory agenda store implementing IEvenementRepository."""

    def __init__(self, *, seed: bool = True) -> None:
        self._items: dict[int, EvenementRead] = {}
        self._next_id: int = 1
        if seed:
            for evenement_in in _seed_events():
                self._store(evenement_in, created_by=1)

    def _store(self, evenement_in: EvenementCreate, created_by: int | None) -> EvenementRead:
        evenement_id = self._next_id
        self._next_id += 1
        record = build_evenement_read(
            evenement_id=evenement_id,
            created_by=created_by,
            evenement_in=evenement_in,
        )
        self._items[evenement_id] = record
        return record

    async def list_all(self) -> list[EvenementRead]:
        return sorted(self._items.values(), key=lambda e: (e.date_debut, e.id_evenement))

    async def get_by_id(self, evenement_id: int) -> EvenementRead | None:
        return self._items.get(evenement_id)

    async def create(self, evenement_in: EvenementCreate, created_by: int) -> EvenementRead:
        return self._store(evenement_in, created_by=created_by)

    async def update(
        self, evenement_id: int, evenement_in: EvenementUpdate
    ) -> EvenementRead | None:
        existing = self._items.get(evenement_id)
        if existing is None:
            return None
        updated = merge_evenement_update(existing, evenement_in)
        self._items[evenement_id] = updated
        return updated

    async def delete(self, evenement_id: int) -> bool:
        return self._items.pop(evenement_id, None) is not None


_global_evenement_repo = InMemoryEvenementRepository()
_global_mysql_evenement_meta: dict[int, dict[str, Any]] = {}


def get_evenement_repository() -> IEvenementRepository:
    if settings.DATABASE_HOST:
        return MySQLEvenementRepository(
            connection_factory=open_mysql_connection,
            meta_store=_global_mysql_evenement_meta,
        )
    return _global_evenement_repo
