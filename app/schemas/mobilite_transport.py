from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _strip_required(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


def _normalize_optional(value: object) -> object:
    if isinstance(value, str):
        return value.strip() or None
    return value


class StatutActiviteChauffeur(StrEnum):
    """Availability status of a solidarity driver."""

    DISPONIBLE = "disponible"
    HORS_SERVICE = "hors_service"


class StatutBonTransport(StrEnum):
    """Lifecycle status of a solidarity transport voucher."""

    ACTIF = "actif"
    UTILISE = "utilise"
    EXPIRE = "expire"


class StatutTrajet(StrEnum):
    """Real-time lifecycle status of a solidarity ride reservation."""

    EN_ATTENTE = "en_attente"
    CONFIRMEE = "confirmee"
    EN_COURS = "en_cours"
    TERMINEE = "terminee"
    ANNULEE = "annulee"


class ItineraireRequest(BaseModel):
    """Input payload for calculating a route between two addresses."""

    adresse_depart: str = Field(..., min_length=2, max_length=255)
    adresse_arrivee: str = Field(..., min_length=2, max_length=255)

    @field_validator("adresse_depart", "adresse_arrivee", mode="before")
    @classmethod
    def strip_addresses(cls, value: object) -> object:
        return _strip_required(value)


class AdresseSuggestionRead(BaseModel):
    """Address autocomplete suggestion for Seine-Saint-Denis (93) and Île-de-France."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    label: str
    commune: str
    code_postal: str
    latitude: float
    longitude: float
    contexte: str = "93, Seine-Saint-Denis, Île-de-France"
    source: Literal["ban", "catalogue_93"] = "catalogue_93"


class ItineraireRead(BaseModel):
    """Calculated road route with coordinates, polyline geometry, steps, and solidarity fare."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    adresse_depart_resolue: str
    adresse_arrivee_resolue: str
    depart_lat: float
    depart_lon: float
    arrivee_lat: float
    arrivee_lon: float
    distance_km: float = Field(..., gt=0)
    duree_minutes: int = Field(..., ge=1)
    geometrie: list[tuple[float, float]]
    etapes: list[str]
    tarif_solidaire_estime: Decimal = Field(..., ge=Decimal("0.00"))
    source_calcul: Literal["osrm", "estimation_locale"]


class VehiculePayload(BaseModel):
    """Vehicle specification attached to a solidarity driver."""

    immatriculation: str = Field(..., min_length=3, max_length=50)
    marque: str = Field(..., min_length=1, max_length=50)
    modele: str = Field(..., min_length=1, max_length=50)
    capacite: int = Field(default=4, ge=1, le=9)
    adapte_pmr: bool = False

    @field_validator("immatriculation", mode="before")
    @classmethod
    def normalize_plate(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("marque", "modele", mode="before")
    @classmethod
    def strip_labels(cls, value: object) -> object:
        return _strip_required(value)


class VehiculeRead(VehiculePayload):
    """Persisted vehicle specification."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id_vehicule: int


class ChauffeurMobiliteProfilUpdate(BaseModel):
    """Payload to create or update a solidarity driver's operational profile & vehicle."""

    num_permis: str = Field(..., min_length=2, max_length=100)
    num_carte_vtc: str | None = Field(default=None, max_length=100)
    en_insertion: bool = True
    zone_intervention: str = Field(..., min_length=2, max_length=150)
    vehicule: VehiculePayload

    @field_validator("num_permis", "zone_intervention", mode="before")
    @classmethod
    def strip_required_fields(cls, value: object) -> object:
        return _strip_required(value)

    @field_validator("num_carte_vtc", mode="before")
    @classmethod
    def normalize_vtc(cls, value: object) -> object:
        return _normalize_optional(value)


class ChauffeurMobiliteProfilRead(BaseModel):
    """Read projection of a driver's operational profile and assigned vehicle."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id_chauffeur: int
    num_permis: str
    num_carte_vtc: str | None = None
    en_insertion: bool
    statut_activite: StatutActiviteChauffeur
    zone_intervention: str
    vehicule: VehiculeRead | None = None


class DisponibiliteUpdate(BaseModel):
    """Toggle payload for a driver's service availability."""

    statut_activite: StatutActiviteChauffeur


class BonTransportCreate(BaseModel):
    """Payload for a partner/admin to allocate a solidarity transport voucher."""

    id_usager: int = Field(..., gt=0)
    montant_charge: Decimal = Field(..., gt=Decimal("0.00"), le=Decimal("500.00"))
    date_expiration: date
    nom_structure: str = Field(default="INGECO Territoires 93", min_length=2, max_length=150)

    @field_validator("nom_structure", mode="before")
    @classmethod
    def strip_structure(cls, value: object) -> object:
        return _strip_required(value)


class BonTransportRead(BaseModel):
    """Read projection of a solidarity transport voucher."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id_bon: int
    code_bon: str
    montant_charge: Decimal
    date_emission: date
    date_expiration: date
    statut: StatutBonTransport
    id_structure: int
    id_usager: int
    nom_structure: str = "INGECO Territoires 93"


class TrajetReservationCreate(BaseModel):
    """Payload for an usager to book a solidarity ride."""

    adresse_depart: str = Field(..., min_length=2, max_length=255)
    adresse_arrivee: str = Field(..., min_length=2, max_length=255)
    date_heure_depart: datetime
    besoin_pmr: bool = False
    code_bon: str | None = Field(default=None, max_length=50)
    canal_reservation: str = Field(default="web", min_length=2, max_length=50)
    motif_deplacement: str | None = Field(default=None, max_length=255)

    @field_validator("adresse_depart", "adresse_arrivee", "canal_reservation", mode="before")
    @classmethod
    def strip_required_fields(cls, value: object) -> object:
        return _strip_required(value)

    @field_validator("code_bon", "motif_deplacement", mode="before")
    @classmethod
    def normalize_optional_fields(cls, value: object) -> object:
        return _normalize_optional(value)

    @field_validator("date_heure_depart", mode="after")
    @classmethod
    def to_naive_local(cls, value: datetime) -> datetime:
        if value.tzinfo is not None:
            return value.astimezone().replace(tzinfo=None)
        return value


class TrajetEvaluationPayload(BaseModel):
    """Rating payload submitted by an usager after ride completion."""

    note_evaluation: int = Field(..., ge=1, le=5)


class TrajetReservationRead(BaseModel):
    """Full solidarity ride projection including calculated driver route & notifications."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id_trajet: int
    canal_reservation: str
    adresse_depart: str
    adresse_arrivee: str
    date_heure_depart: datetime
    statut_trajet: StatutTrajet
    tarif_total: Decimal
    reste_a_charger_usager: Decimal
    note_evaluation: int | None = None
    id_usager: int
    id_chauffeur: int | None = None
    id_bon: int | None = None
    besoin_pmr: bool = False
    motif_deplacement: str | None = None
    itineraire: ItineraireRead
    nom_usager: str | None = None
    nom_chauffeur: str | None = None
    vehicule_resume: str | None = None
    code_bon_applique: str | None = None
    montant_bon_applique: Decimal = Decimal("0.00")
    notifications: list[str] = Field(default_factory=list)


class TrajetCreateData(BaseModel):
    """Internal persistence DTO for creating a ride reservation."""

    model_config = ConfigDict(frozen=True)

    usager_id: int
    trajet_in: TrajetReservationCreate
    itineraire: ItineraireRead
    tarif_total: Decimal
    reste_a_charger_usager: Decimal
    nom_usager: str | None = None
    id_bon: int | None = None
    code_bon_applique: str | None = None
    montant_bon_applique: Decimal = Decimal("0.00")
    notifications: list[str] = Field(default_factory=list)


class TrajetUpdateData(BaseModel):
    """Internal patch DTO for updating ride status, driver assignment, or rating."""

    model_config = ConfigDict(frozen=True)

    statut_trajet: StatutTrajet | None = None
    id_chauffeur: int | None = None
    nom_chauffeur: str | None = None
    vehicule_resume: str | None = None
    note_evaluation: int | None = None
    notification: str | None = None
    itineraire: ItineraireRead | None = None
    updated_at: datetime | None = None


class PositionChauffeurUpdate(BaseModel):
    """Live GPS coordinate update pushed by the assigned solidarity driver."""

    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    heading: float | None = Field(default=None, ge=0.0, le=360.0)
    speed_kmh: float | None = Field(default=None, ge=0.0, le=220.0)


class TrajetSuiviLiveRead(BaseModel):
    """Real-time ride tracking snapshot streamed to the passenger, driver, or admin."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id_trajet: int
    statut_trajet: StatutTrajet
    latitude: float
    longitude: float
    heading: float | None = None
    speed_kmh: float | None = None
    distance_restante_km: float = Field(..., ge=0.0)
    eta_minutes: int = Field(..., ge=0)
    progression_pct: int = Field(..., ge=0, le=100)
    source_position: Literal["gps_chauffeur", "estimation"]
    updated_at: datetime
    nom_chauffeur: str | None = None
    vehicule_resume: str | None = None
