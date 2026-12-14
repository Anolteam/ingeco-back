from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.evenement import _normalize_optional_str, _strip_required_str
from app.schemas.mobilite_transport import ItineraireRead


def _clean_list(value: object) -> object:
    return (
        [item.strip() for item in value if isinstance(item, str) and item.strip()]
        if isinstance(value, list)
        else value
    )


class CategoriePointMobilite(StrEnum):
    """Categories of mobility points displayed on the territorial map."""

    TRANSPORT_COMMUN = "transport_commun"
    VELO_PARTAGE = "velo_partage"
    AIDE_NAVIGO = "aide_navigo"
    GARAGE_SOLIDAIRE = "garage_solidaire"
    AUTO_ECOLE_SOLIDAIRE = "auto_ecole_solidaire"


class TypeDispositifMobilite(StrEnum):
    """Types of solidarity mobility support programs."""

    AIDE_TRANSPORT = "aide_transport"
    MICROCREDIT_VEHICULE = "microcredit_vehicule"
    GARAGE_SOLIDAIRE = "garage_solidaire"
    AIDE_PERMIS = "aide_permis"


class StatutInsertionDiagnostic(StrEnum):
    """User situation used to tailor the personalized mobility diagnostic."""

    RSA_ASS = "rsa_ass"
    JEUNE_16_25 = "jeune_16_25"
    DEMANDEUR_EMPLOI = "demandeur_emploi"
    SALARIE_INSERTION = "salarie_insertion"
    AUTRE = "autre"


class NiveauFrein(StrEnum):
    """Overall severity level of peripheral mobility barriers."""

    FAIBLE = "faible"
    MODERE = "modere"
    ELEVE = "eleve"


class StatutValidationPoint(StrEnum):
    """Moderation workflow status for territorial mobility / POI points."""

    EN_ATTENTE = "en_attente"
    VALIDE = "valide"
    REFUSE = "refuse"


class PointMobiliteCreate(BaseModel):
    """Payload to publish a new mobility point in Seine-Saint-Denis."""

    nom: str = Field(..., min_length=1, max_length=150)
    categorie: CategoriePointMobilite
    description: str = Field(default="", max_length=1000)
    adresse: str = Field(..., min_length=1, max_length=255)
    commune: str = Field(..., min_length=1, max_length=100)
    code_postal: str = Field(..., pattern=r"^\d{5}$")
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    accessible_pmr: bool = False
    horaires: str | None = Field(default=None, max_length=150)
    lien_externe: str | None = Field(default=None, max_length=255)

    @field_validator("nom", "adresse", "commune", mode="before")
    @classmethod
    def strip_required_fields(cls, value: object) -> object:
        return _strip_required_str(value)

    @field_validator("description", mode="before")
    @classmethod
    def normalize_description(cls, value: object) -> object:
        if value is None:
            return ""
        return value.strip() if isinstance(value, str) else value

    @field_validator("horaires", "lien_externe", mode="before")
    @classmethod
    def normalize_optional_fields(cls, value: object) -> object:
        return _normalize_optional_str(value)


class PointMobiliteProposalCreate(BaseModel):
    """Lightweight payload for an usager proposing a POI with optional description & GPS."""

    nom: str = Field(..., min_length=1, max_length=150)
    categorie: CategoriePointMobilite
    description: str = Field(default="", max_length=1000)
    adresse: str = Field(..., min_length=1, max_length=255)
    commune: str = Field(..., min_length=1, max_length=100)
    code_postal: str = Field(..., pattern=r"^\d{5}$")
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    accessible_pmr: bool = False
    horaires: str | None = Field(default=None, max_length=150)
    lien_externe: str | None = Field(default=None, max_length=255)

    @field_validator("nom", "adresse", "commune", mode="before")
    @classmethod
    def strip_required_fields(cls, value: object) -> object:
        return _strip_required_str(value)

    @field_validator("description", mode="before")
    @classmethod
    def normalize_description(cls, value: object) -> object:
        if value is None:
            return ""
        return value.strip() if isinstance(value, str) else value

    @field_validator("horaires", "lien_externe", mode="before")
    @classmethod
    def normalize_optional_fields(cls, value: object) -> object:
        return _normalize_optional_str(value)


class PointMobiliteModerationDecision(BaseModel):
    """Moderator or admin validation decision on a proposed mobility / POI point."""

    statut_validation: Literal[StatutValidationPoint.VALIDE, StatutValidationPoint.REFUSE]
    motif_moderation: str | None = Field(default=None, max_length=500)

    @field_validator("motif_moderation", mode="before")
    @classmethod
    def normalize_motif(cls, value: object) -> object:
        return _normalize_optional_str(value)


class PointMobiliteRead(PointMobiliteCreate):
    """Persisted mobility point read projection."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id_point: int
    created_by: int | None = None
    statut_validation: StatutValidationPoint = StatutValidationPoint.VALIDE
    motif_moderation: str | None = None


class PointMobiliteFilters(BaseModel):
    """Query filters for territorial mobility points."""

    categorie: CategoriePointMobilite | None = None
    commune: str | None = Field(default=None, max_length=100)
    accessible_pmr: bool | None = None
    search: str | None = Field(default=None, max_length=100)


class DispositifMobiliteCreate(BaseModel):
    """Payload to publish a solidarity mobility aid/device."""

    titre: str = Field(..., min_length=1, max_length=150)
    type_dispositif: TypeDispositifMobilite
    organisme: str = Field(..., min_length=1, max_length=150)
    description: str = Field(..., min_length=1, max_length=1500)
    criteres_eligibilite: str = Field(..., min_length=1, max_length=1000)
    montant_aide: str = Field(..., min_length=1, max_length=120)
    etapes_demande: list[str] = Field(default_factory=list, max_length=10)
    lien_externe: str | None = Field(default=None, max_length=255)
    communes_couvertes: list[str] = Field(default_factory=list, max_length=20)

    @field_validator(
        "titre",
        "organisme",
        "description",
        "criteres_eligibilite",
        "montant_aide",
        mode="before",
    )
    @classmethod
    def strip_required_fields(cls, value: object) -> object:
        return _strip_required_str(value)

    @field_validator("lien_externe", mode="before")
    @classmethod
    def normalize_optional_fields(cls, value: object) -> object:
        return _normalize_optional_str(value)

    @field_validator("etapes_demande", "communes_couvertes", mode="before")
    @classmethod
    def normalize_lists(cls, value: object) -> object:
        return _clean_list(value)


class DispositifMobiliteRead(DispositifMobiliteCreate):
    """Persisted solidarity mobility aid/device projection."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id_dispositif: int
    created_by: int | None = None


class DispositifMobiliteFilters(BaseModel):
    """Query filters for solidarity mobility devices."""

    type_dispositif: TypeDispositifMobilite | None = None
    search: str | None = Field(default=None, max_length=100)


class SolutionRecommandee(BaseModel):
    """Actionable recommendation returned by a mobility diagnostic."""

    model_config = ConfigDict(frozen=True)

    categorie: str
    titre: str
    description: str
    priorite: int = Field(default=1, ge=1, le=5)


class DiagnosticMobiliteCreate(BaseModel):
    """Input payload for a personalized mobility diagnostic to an outlying training site."""

    adresse_depart: str = Field(..., min_length=2, max_length=255)
    adresse_destination_formation: str = Field(..., min_length=2, max_length=255)
    intitule_formation: str = Field(..., min_length=2, max_length=150)
    horaires_decales: bool = False
    permis_b: bool = False
    vehicule_personnel: bool = False
    besoin_pmr: bool = False
    statut_insertion: StatutInsertionDiagnostic = StatutInsertionDiagnostic.DEMANDEUR_EMPLOI

    @field_validator(
        "adresse_depart",
        "adresse_destination_formation",
        "intitule_formation",
        mode="before",
    )
    @classmethod
    def strip_required_fields(cls, value: object) -> object:
        return _strip_required_str(value)


class DiagnosticMobiliteRead(BaseModel):
    """Result of a personalized mobility diagnostic with calculated route & recommendations."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id_diagnostic: int
    id_utilisateur: int | None = None
    date_diagnostic: datetime
    adresse_depart: str
    adresse_destination_formation: str
    intitule_formation: str
    horaires_decales: bool
    permis_b: bool
    vehicule_personnel: bool
    besoin_pmr: bool
    statut_insertion: StatutInsertionDiagnostic
    itineraire: ItineraireRead
    niveau_frein: NiveauFrein
    freins_identifies: list[str]
    solutions_recommandees: list[SolutionRecommandee]
