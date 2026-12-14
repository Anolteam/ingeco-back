from datetime import date
from typing import Any

from app.core.config import settings
from app.repositories.mobilite_transport_repository import (
    IMobiliteTransportRepository,
    build_trajet_read,
)
from app.repositories.mysql_mobilite_transport_repository import MySQLMobiliteTransportRepository
from app.repositories.mysql_user_repository import open_mysql_connection
from app.schemas.mobilite_transport import (
    BonTransportCreate,
    BonTransportRead,
    ChauffeurMobiliteProfilRead,
    ChauffeurMobiliteProfilUpdate,
    StatutActiviteChauffeur,
    StatutBonTransport,
    StatutTrajet,
    TrajetCreateData,
    TrajetReservationRead,
    TrajetUpdateData,
    VehiculeRead,
)


class InMemoryMobiliteTransportRepository(IMobiliteTransportRepository):
    """In-memory adapter for drivers, vouchers, and solidarity ride reservations."""

    def __init__(self) -> None:
        self._chauffeurs: dict[int, ChauffeurMobiliteProfilRead] = {}
        self._next_vehicule_id = 1
        self._bons: dict[int, BonTransportRead] = {}
        self._next_bon_id = 1
        self._trajets: dict[int, TrajetReservationRead] = {}
        self._next_trajet_id = 1
        self._refusals: dict[int, set[int]] = {}

    async def get_chauffeur_profil(self, chauffeur_id: int) -> ChauffeurMobiliteProfilRead | None:
        return self._chauffeurs.get(chauffeur_id)

    async def upsert_chauffeur_profil(
        self,
        chauffeur_id: int,
        payload: ChauffeurMobiliteProfilUpdate,
        *,
        zone_default: str = "Seine-Saint-Denis (93)",
    ) -> ChauffeurMobiliteProfilRead:
        existing = self._chauffeurs.get(chauffeur_id)
        vehicule_id = (
            existing.vehicule.id_vehicule
            if existing is not None and existing.vehicule is not None
            else self._next_vehicule_id
        )
        if existing is None or existing.vehicule is None:
            self._next_vehicule_id += 1
        statut = (
            existing.statut_activite if existing is not None else StatutActiviteChauffeur.DISPONIBLE
        )
        profil = ChauffeurMobiliteProfilRead(
            id_chauffeur=chauffeur_id,
            num_permis=payload.num_permis,
            num_carte_vtc=payload.num_carte_vtc,
            en_insertion=payload.en_insertion,
            statut_activite=statut,
            zone_intervention=payload.zone_intervention or zone_default,
            vehicule=VehiculeRead(id_vehicule=vehicule_id, **payload.vehicule.model_dump()),
        )
        self._chauffeurs[chauffeur_id] = profil
        return profil

    async def update_chauffeur_statut(
        self,
        chauffeur_id: int,
        statut_activite: StatutActiviteChauffeur,
    ) -> ChauffeurMobiliteProfilRead | None:
        existing = self._chauffeurs.get(chauffeur_id)
        if existing is None:
            return None
        updated = existing.model_copy(update={"statut_activite": statut_activite})
        self._chauffeurs[chauffeur_id] = updated
        return updated

    async def list_bons_by_usager(self, usager_id: int) -> list[BonTransportRead]:
        items = [b for b in self._bons.values() if b.id_usager == usager_id]
        return sorted(items, key=lambda b: b.id_bon, reverse=True)

    async def get_bon_by_code(self, code_bon: str) -> BonTransportRead | None:
        normalized = code_bon.strip().upper()
        for bon in self._bons.values():
            if bon.code_bon.upper() == normalized:
                return bon
        return None

    async def get_bon_by_id(self, bon_id: int) -> BonTransportRead | None:
        return self._bons.get(bon_id)

    async def create_bon(
        self,
        bon_in: BonTransportCreate,
        code_bon: str,
    ) -> BonTransportRead:
        bon_id = self._next_bon_id
        self._next_bon_id += 1
        record = BonTransportRead(
            id_bon=bon_id,
            code_bon=code_bon.strip().upper(),
            montant_charge=bon_in.montant_charge,
            date_emission=date.today(),
            date_expiration=bon_in.date_expiration,
            statut=StatutBonTransport.ACTIF,
            id_structure=1,
            id_usager=bon_in.id_usager,
            nom_structure=bon_in.nom_structure,
        )
        self._bons[bon_id] = record
        return record

    async def update_bon_statut(
        self,
        bon_id: int,
        statut: StatutBonTransport,
    ) -> BonTransportRead | None:
        existing = self._bons.get(bon_id)
        if existing is None:
            return None
        updated = existing.model_copy(update={"statut": statut})
        self._bons[bon_id] = updated
        return updated

    async def create_trajet(self, data: TrajetCreateData) -> TrajetReservationRead:
        trajet_id = self._next_trajet_id
        self._next_trajet_id += 1
        record = build_trajet_read(trajet_id, data)
        self._trajets[trajet_id] = record
        return record

    async def get_trajet_by_id(self, trajet_id: int) -> TrajetReservationRead | None:
        return self._trajets.get(trajet_id)

    @staticmethod
    def _matches_filters(
        trajet: TrajetReservationRead,
        *,
        date_depart: date | None = None,
        statut: StatutTrajet | None = None,
    ) -> bool:
        if date_depart is not None and trajet.date_heure_depart.date() != date_depart:
            return False
        return not (statut is not None and trajet.statut_trajet != statut)

    async def list_trajets_by_usager(
        self,
        usager_id: int,
        *,
        date_depart: date | None = None,
    ) -> list[TrajetReservationRead]:
        items = [
            t
            for t in self._trajets.values()
            if t.id_usager == usager_id and self._matches_filters(t, date_depart=date_depart)
        ]
        return sorted(items, key=lambda t: (t.date_heure_depart, t.id_trajet), reverse=True)

    async def list_courses_for_chauffeur(
        self,
        chauffeur_id: int,
        *,
        date_depart: date | None = None,
        statut: StatutTrajet | None = None,
    ) -> list[TrajetReservationRead]:
        results: list[TrajetReservationRead] = []
        for trajet in self._trajets.values():
            refused_by = self._refusals.get(trajet.id_trajet, set())
            is_mine = trajet.id_chauffeur == chauffeur_id
            is_open_pending = (
                trajet.statut_trajet == StatutTrajet.EN_ATTENTE
                and trajet.id_chauffeur is None
                and chauffeur_id not in refused_by
            )
            if (is_mine or is_open_pending) and self._matches_filters(
                trajet, date_depart=date_depart, statut=statut
            ):
                results.append(trajet)
        return sorted(results, key=lambda t: (t.date_heure_depart, t.id_trajet))

    async def list_all_trajets(
        self,
        *,
        date_depart: date | None = None,
        statut: StatutTrajet | None = None,
    ) -> list[TrajetReservationRead]:
        items = [
            t
            for t in self._trajets.values()
            if self._matches_filters(t, date_depart=date_depart, statut=statut)
        ]
        return sorted(items, key=lambda t: (t.date_heure_depart, -t.id_trajet))

    async def mark_trajet_refused(self, trajet_id: int, chauffeur_id: int) -> None:
        self._refusals.setdefault(trajet_id, set()).add(chauffeur_id)

    async def update_trajet(
        self,
        trajet_id: int,
        patch: TrajetUpdateData,
    ) -> TrajetReservationRead | None:
        existing = self._trajets.get(trajet_id)
        if existing is None:
            return None
        updates: dict[str, Any] = {}
        for field in (
            "statut_trajet",
            "id_chauffeur",
            "nom_chauffeur",
            "vehicule_resume",
            "note_evaluation",
            "itineraire",
        ):
            value = getattr(patch, field)
            if value is not None:
                updates[field] = value
        if patch.notification is not None:
            updates["notifications"] = [*existing.notifications, patch.notification]
        updated = existing.model_copy(update=updates)
        self._trajets[trajet_id] = updated
        return updated


_global_mobilite_transport_repo = InMemoryMobiliteTransportRepository()
_global_mysql_transport_meta: dict[str, Any] = {}


def get_mobilite_transport_repository() -> IMobiliteTransportRepository:
    if settings.DATABASE_HOST:
        return MySQLMobiliteTransportRepository(
            connection_factory=open_mysql_connection,
            meta_store=_global_mysql_transport_meta,
        )
    return _global_mobilite_transport_repo
