from datetime import UTC, datetime
from enum import StrEnum

from pydantic import (
    AnyHttpUrl,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


class TypeEquipement(StrEnum):
    POSTE_INFORMATIQUE = "poste_informatique"
    SCANNER = "scanner"
    IMPRIMANTE = "imprimante"
    SALLE_COWORKING = "salle_coworking"


RESERVABLE_TYPES = frozenset({TypeEquipement.POSTE_INFORMATIQUE, TypeEquipement.SALLE_COWORKING})


class CategorieRessource(StrEnum):
    BUREAUTIQUE = "bureautique"
    CREATIF = "creatif"
    RESSOURCE_NUMERIQUE = "ressource_numerique"
    INTELLIGENCE_ARTIFICIELLE = "intelligence_artificielle"


class StatutReservation(StrEnum):
    EN_ATTENTE = "en_attente"
    CONFIRMEE = "confirmee"
    REFUSEE = "refusee"
    ANNULEE = "annulee"


class InputModel(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class EquipementCreate(InputModel):
    """One physical workstation, room, scanner or printer, rather than a quantity pool."""

    nom: str = Field(..., min_length=1, max_length=150)
    description: str = Field(..., min_length=1, max_length=5000)
    type_equipement: TypeEquipement
    localisation: str = Field(..., min_length=1, max_length=250)
    disponible: bool = True


class EquipementUpdate(InputModel):
    nom: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = Field(default=None, min_length=1, max_length=5000)
    type_equipement: TypeEquipement | None = None
    localisation: str | None = Field(default=None, min_length=1, max_length=250)
    disponible: bool | None = None

    @model_validator(mode="after")
    def validate_changes(self) -> "EquipementUpdate":
        if not self.model_fields_set or any(
            getattr(self, name) is None for name in self.model_fields_set
        ):
            raise ValueError("Provide at least one non-null equipment field")
        return self


class EquipementRead(EquipementCreate):
    model_config = ConfigDict(frozen=True)

    id_equipement: int
    created_at: datetime
    updated_at: datetime


class RessourceCreate(InputModel):
    """An editorial resource or tool link, including introductions to generative AI."""

    titre: str = Field(..., min_length=1, max_length=150)
    description: str = Field(..., min_length=1, max_length=5000)
    categorie: CategorieRessource
    url: AnyHttpUrl | None = None
    contenu: str | None = Field(default=None, max_length=10000)

    @field_validator("contenu")
    @classmethod
    def normalize_content(cls, value: str | None) -> str | None:
        return value or None


class RessourceUpdate(InputModel):
    titre: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = Field(default=None, min_length=1, max_length=5000)
    categorie: CategorieRessource | None = None
    url: AnyHttpUrl | None = None
    contenu: str | None = Field(default=None, max_length=10000)

    @field_validator("titre", "description", "categorie", mode="before")
    @classmethod
    def reject_null_required_field(cls, value: object) -> object:
        if value is None:
            raise ValueError("Required resource fields cannot be null")
        return value

    @model_validator(mode="after")
    def require_changes(self) -> "RessourceUpdate":
        if not self.model_fields_set:
            raise ValueError("Provide at least one resource field")
        return self


class RessourceRead(RessourceCreate):
    model_config = ConfigDict(frozen=True)

    id_ressource: int
    created_at: datetime
    updated_at: datetime


class Creneau(InputModel):
    """Timezone-aware interval; touching endpoints do not overlap."""

    debut: AwareDatetime
    fin: AwareDatetime

    @field_validator("debut", "fin")
    @classmethod
    def normalize_utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def validate_interval(self) -> "Creneau":
        if self.fin <= self.debut:
            raise ValueError("The end of a reservation must be after its start")
        return self


class ReservationBase(Creneau):
    id_equipement: int = Field(..., gt=0)
    motif: str | None = Field(default=None, max_length=2000)

    @field_validator("motif")
    @classmethod
    def normalize_reason(cls, value: str | None) -> str | None:
        return value or None


class ReservationCreate(ReservationBase):
    @model_validator(mode="after")
    def require_future_start(self) -> "ReservationCreate":
        if self.debut <= datetime.now(UTC):
            raise ValueError("A reservation must start in the future")
        return self


class ReservationRead(ReservationBase):
    model_config = ConfigDict(frozen=True)

    id_reservation: int
    id_utilisateur: int
    statut: StatutReservation = StatutReservation.EN_ATTENTE
    message_admin: str | None = None
    created_at: datetime
    updated_at: datetime


class ReservationDecision(InputModel):
    statut: StatutReservation
    message_admin: str | None = Field(default=None, max_length=2000)

    @field_validator("statut")
    @classmethod
    def validate_decision(cls, value: StatutReservation) -> StatutReservation:
        if value not in (StatutReservation.CONFIRMEE, StatutReservation.REFUSEE):
            raise ValueError("An administrator can confirm or refuse a pending request")
        return value

    @field_validator("message_admin")
    @classmethod
    def normalize_message(cls, value: str | None) -> str | None:
        return value or None
