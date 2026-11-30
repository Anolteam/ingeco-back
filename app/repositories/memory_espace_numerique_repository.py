from datetime import UTC, datetime

from app.core.exceptions import ConflictException, NotFoundException
from app.repositories.espace_numerique_repository import IEspaceNumeriqueRepository
from app.schemas.espace_numerique import (
    RESERVABLE_TYPES,
    Creneau,
    EquipementCreate,
    EquipementRead,
    EquipementUpdate,
    ReservationCreate,
    ReservationDecision,
    ReservationRead,
    RessourceCreate,
    RessourceRead,
    RessourceUpdate,
    StatutReservation,
)

ACTIVE_STATUSES = frozenset({StatutReservation.EN_ATTENTE, StatutReservation.CONFIRMEE})


class InMemoryEspaceNumeriqueRepository(IEspaceNumeriqueRepository):
    """Single-process prototype storage, lost on restart, independent of DATABASE_HOST.

    Mutating methods do not suspend between checking constraints and writing data.
    A future SQL adapter must provide equivalent guarantees through transactions/locking.
    """

    def __init__(self) -> None:
        self._equipements: dict[int, EquipementRead] = {}
        self._ressources: dict[int, RessourceRead] = {}
        self._reservations: dict[int, ReservationRead] = {}
        self._next_ids = {"equipement": 1, "ressource": 1, "reservation": 1}

    def _allocate_id(self, kind: str) -> int:
        identifier = self._next_ids[kind]
        self._next_ids[kind] += 1
        return identifier

    async def list_equipements(self) -> list[EquipementRead]:
        return sorted(self._equipements.values(), key=lambda item: item.id_equipement)

    async def get_equipement(self, equipement_id: int) -> EquipementRead | None:
        return self._equipements.get(equipement_id)

    async def create_equipement(self, data: EquipementCreate) -> EquipementRead:
        now = datetime.now(UTC)
        item = EquipementRead(
            **data.model_dump(),
            id_equipement=self._allocate_id("equipement"),
            created_at=now,
            updated_at=now,
        )
        self._equipements[item.id_equipement] = item
        return item

    async def update_equipement(
        self, equipement_id: int, data: EquipementUpdate
    ) -> EquipementRead | None:
        existing = self._equipements.get(equipement_id)
        if existing is None:
            return None
        changes = data.model_dump(exclude_unset=True)
        linked = [
            item for item in self._reservations.values() if item.id_equipement == equipement_id
        ]
        if (
            linked
            and changes.get("type_equipement", existing.type_equipement) != existing.type_equipement
        ):
            raise ConflictException("Cannot change the type of equipment with reservation history")
        if changes.get("disponible") is False and any(
            item.statut == StatutReservation.CONFIRMEE and item.fin > datetime.now(UTC)
            for item in linked
        ):
            raise ConflictException(
                "Cancel upcoming confirmed reservations before disabling equipment"
            )
        updated = EquipementRead.model_validate(
            {**existing.model_dump(), **changes, "updated_at": datetime.now(UTC)}
        )
        self._equipements[equipement_id] = updated
        return updated

    async def delete_equipement(self, equipement_id: int) -> bool:
        if any(item.id_equipement == equipement_id for item in self._reservations.values()):
            raise ConflictException("Cannot delete equipment with reservation history")
        return self._equipements.pop(equipement_id, None) is not None

    async def list_ressources(self) -> list[RessourceRead]:
        return sorted(self._ressources.values(), key=lambda item: item.id_ressource)

    async def get_ressource(self, ressource_id: int) -> RessourceRead | None:
        return self._ressources.get(ressource_id)

    async def create_ressource(self, data: RessourceCreate) -> RessourceRead:
        now = datetime.now(UTC)
        item = RessourceRead(
            **data.model_dump(),
            id_ressource=self._allocate_id("ressource"),
            created_at=now,
            updated_at=now,
        )
        self._ressources[item.id_ressource] = item
        return item

    async def update_ressource(
        self, ressource_id: int, data: RessourceUpdate
    ) -> RessourceRead | None:
        existing = self._ressources.get(ressource_id)
        if existing is None:
            return None
        updated = RessourceRead.model_validate(
            {
                **existing.model_dump(),
                **data.model_dump(exclude_unset=True),
                "updated_at": datetime.now(UTC),
            }
        )
        self._ressources[ressource_id] = updated
        return updated

    async def delete_ressource(self, ressource_id: int) -> bool:
        return self._ressources.pop(ressource_id, None) is not None

    def _require_reservable(self, equipement_id: int) -> EquipementRead:
        equipment = self._equipements.get(equipement_id)
        if equipment is None:
            raise NotFoundException("Equipment not found")
        if not equipment.disponible or equipment.type_equipement not in RESERVABLE_TYPES:
            raise ConflictException(
                "Only available workstations and coworking rooms can be reserved"
            )
        return equipment

    def _overlapping(self, equipement_id: int, slot: Creneau) -> list[ReservationRead]:
        return [
            item
            for item in self._reservations.values()
            if item.id_equipement == equipement_id
            and item.debut < slot.fin
            and slot.debut < item.fin
        ]

    async def create_reservation(self, data: ReservationCreate, user_id: int) -> ReservationRead:
        self._require_reservable(data.id_equipement)
        overlapping = self._overlapping(data.id_equipement, data)
        if any(item.statut == StatutReservation.CONFIRMEE for item in overlapping):
            raise ConflictException(
                "This equipment is already booked during the requested interval"
            )
        if any(
            item.id_utilisateur == user_id and item.statut in ACTIVE_STATUSES
            for item in overlapping
        ):
            raise ConflictException(
                "This account already has an overlapping request for this equipment"
            )
        now = datetime.now(UTC)
        item = ReservationRead(
            **data.model_dump(),
            id_reservation=self._allocate_id("reservation"),
            id_utilisateur=user_id,
            created_at=now,
            updated_at=now,
        )
        self._reservations[item.id_reservation] = item
        return item

    async def get_reservation(self, reservation_id: int) -> ReservationRead | None:
        return self._reservations.get(reservation_id)

    async def list_reservations(
        self,
        *,
        user_id: int | None = None,
        equipement_id: int | None = None,
        statut: StatutReservation | None = None,
    ) -> list[ReservationRead]:
        return sorted(
            (
                item
                for item in self._reservations.values()
                if (user_id is None or item.id_utilisateur == user_id)
                and (equipement_id is None or item.id_equipement == equipement_id)
                and (statut is None or item.statut == statut)
            ),
            key=lambda item: item.id_reservation,
            reverse=True,
        )

    async def decide_reservation(
        self, reservation_id: int, decision: ReservationDecision
    ) -> ReservationRead | None:
        existing = self._reservations.get(reservation_id)
        if existing is None:
            return None
        if existing.statut != StatutReservation.EN_ATTENTE:
            raise ConflictException("Only pending reservation requests can be decided")
        if decision.statut == StatutReservation.CONFIRMEE:
            self._require_reservable(existing.id_equipement)
            if existing.debut <= datetime.now(UTC):
                raise ConflictException(
                    "A reservation that has already started cannot be confirmed"
                )
            if any(
                item.statut == StatutReservation.CONFIRMEE
                for item in self._overlapping(existing.id_equipement, existing)
            ):
                raise ConflictException(
                    "Another reservation has already been confirmed for this interval"
                )
        updated = existing.model_copy(
            update={**decision.model_dump(), "updated_at": datetime.now(UTC)}
        )
        self._reservations[reservation_id] = updated
        return updated

    async def cancel_reservation(self, reservation_id: int) -> ReservationRead | None:
        existing = self._reservations.get(reservation_id)
        if existing is None or existing.statut == StatutReservation.ANNULEE:
            return existing
        if existing.statut not in ACTIVE_STATUSES:
            raise ConflictException("A refused reservation cannot be cancelled")
        updated = existing.model_copy(
            update={"statut": StatutReservation.ANNULEE, "updated_at": datetime.now(UTC)}
        )
        self._reservations[reservation_id] = updated
        return updated


_global_espace_numerique_repo = InMemoryEspaceNumeriqueRepository()


def get_espace_numerique_repository() -> IEspaceNumeriqueRepository:
    return _global_espace_numerique_repo
