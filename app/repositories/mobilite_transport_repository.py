from abc import ABC, abstractmethod
from datetime import date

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
)


def build_trajet_read(trajet_id: int, data: TrajetCreateData) -> TrajetReservationRead:
    """Construct a persisted TrajetReservationRead from creation DTO."""
    return TrajetReservationRead(
        id_trajet=trajet_id,
        canal_reservation=data.trajet_in.canal_reservation,
        adresse_depart=data.trajet_in.adresse_depart,
        adresse_arrivee=data.trajet_in.adresse_arrivee,
        date_heure_depart=data.trajet_in.date_heure_depart,
        statut_trajet=StatutTrajet.EN_ATTENTE,
        tarif_total=data.tarif_total,
        reste_a_charger_usager=data.reste_a_charger_usager,
        note_evaluation=None,
        id_usager=data.usager_id,
        id_chauffeur=None,
        id_bon=data.id_bon,
        besoin_pmr=data.trajet_in.besoin_pmr,
        motif_deplacement=data.trajet_in.motif_deplacement,
        itineraire=data.itineraire,
        nom_usager=data.nom_usager,
        nom_chauffeur=None,
        vehicule_resume=None,
        code_bon_applique=data.code_bon_applique,
        montant_bon_applique=data.montant_bon_applique,
        notifications=list(data.notifications),
    )


class IMobiliteTransportRepository(ABC):
    """Outbound port for drivers, solidarity vouchers, and ride reservations."""

    @abstractmethod
    async def get_chauffeur_profil(self, chauffeur_id: int) -> ChauffeurMobiliteProfilRead | None:
        """Retrieve a driver's operational profile and vehicle."""

    @abstractmethod
    async def upsert_chauffeur_profil(
        self,
        chauffeur_id: int,
        payload: ChauffeurMobiliteProfilUpdate,
        *,
        zone_default: str = "Seine-Saint-Denis (93)",
    ) -> ChauffeurMobiliteProfilRead:
        """Create or update a driver's operational profile and assigned vehicle."""

    @abstractmethod
    async def update_chauffeur_statut(
        self,
        chauffeur_id: int,
        statut_activite: StatutActiviteChauffeur,
    ) -> ChauffeurMobiliteProfilRead | None:
        """Update a driver's availability status (disponible / hors_service)."""

    @abstractmethod
    async def list_bons_by_usager(self, usager_id: int) -> list[BonTransportRead]:
        """List all solidarity transport vouchers owned by an usager."""

    @abstractmethod
    async def get_bon_by_code(self, code_bon: str) -> BonTransportRead | None:
        """Find a solidarity transport voucher by its unique code."""

    @abstractmethod
    async def get_bon_by_id(self, bon_id: int) -> BonTransportRead | None:
        """Find a solidarity transport voucher by ID."""

    @abstractmethod
    async def create_bon(
        self,
        bon_in: BonTransportCreate,
        code_bon: str,
    ) -> BonTransportRead:
        """Create a new solidarity transport voucher."""

    @abstractmethod
    async def update_bon_statut(
        self,
        bon_id: int,
        statut: StatutBonTransport,
    ) -> BonTransportRead | None:
        """Update the status of a solidarity transport voucher."""

    @abstractmethod
    async def create_trajet(self, data: TrajetCreateData) -> TrajetReservationRead:
        """Persist a new solidarity ride reservation."""

    @abstractmethod
    async def get_trajet_by_id(self, trajet_id: int) -> TrajetReservationRead | None:
        """Retrieve a ride reservation by ID."""

    @abstractmethod
    async def list_trajets_by_usager(
        self,
        usager_id: int,
        *,
        date_depart: date | None = None,
    ) -> list[TrajetReservationRead]:
        """List ride reservations requested by an usager, optionally filtered by date."""

    @abstractmethod
    async def list_courses_for_chauffeur(
        self,
        chauffeur_id: int,
        *,
        date_depart: date | None = None,
        statut: StatutTrajet | None = None,
    ) -> list[TrajetReservationRead]:
        """List pending and driver-assigned rides, optionally filtered by date/status."""

    @abstractmethod
    async def list_all_trajets(
        self,
        *,
        date_depart: date | None = None,
        statut: StatutTrajet | None = None,
    ) -> list[TrajetReservationRead]:
        """List all solidarity rides for admin supervision, optionally filtered."""

    @abstractmethod
    async def mark_trajet_refused(self, trajet_id: int, chauffeur_id: int) -> None:
        """Record that a specific driver declined a pending ride request."""

    @abstractmethod
    async def update_trajet(
        self,
        trajet_id: int,
        patch: TrajetUpdateData,
    ) -> TrajetReservationRead | None:
        """Apply state transitions, driver assignment, rating, or notification append."""
