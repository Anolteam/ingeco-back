from datetime import UTC, datetime

from app.core.exceptions import ForbiddenException, NotFoundException
from app.repositories.espace_numerique_repository import IEspaceNumeriqueRepository
from app.schemas.espace_numerique import (
    CategorieRessource,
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
    TypeEquipement,
)
from app.schemas.user import TypeProfil, UserRead


class EspaceNumeriqueService:
    """Space 5 catalogue, access control and reservation use cases."""

    def __init__(self, repository: IEspaceNumeriqueRepository) -> None:
        self._repo = repository

    @staticmethod
    def _ensure_admin(current_user: UserRead) -> None:
        if current_user.type_profil != TypeProfil.ADMIN:
            raise ForbiddenException("Only administrators can manage this digital workspace")

    @staticmethod
    def _ensure_owner_or_admin(item: ReservationRead, current_user: UserRead) -> None:
        if (
            item.id_utilisateur != current_user.id_utilisateur
            and current_user.type_profil != TypeProfil.ADMIN
        ):
            raise ForbiddenException(
                "Only the applicant or an administrator can access this reservation"
            )

    async def list_equipements(
        self,
        type_equipement: TypeEquipement | None = None,
        search: str | None = None,
        disponible: bool | None = None,
    ) -> list[EquipementRead]:
        term = search.strip().casefold() if search else ""
        return [
            item
            for item in await self._repo.list_equipements()
            if (type_equipement is None or item.type_equipement == type_equipement)
            and (disponible is None or item.disponible == disponible)
            and (
                not term or term in f"{item.nom} {item.description} {item.localisation}".casefold()
            )
        ]

    async def get_equipement(self, equipement_id: int) -> EquipementRead:
        item = await self._repo.get_equipement(equipement_id)
        if item is None:
            raise NotFoundException("Equipment not found")
        return item

    async def create_equipement(self, data: EquipementCreate, user: UserRead) -> EquipementRead:
        self._ensure_admin(user)
        return await self._repo.create_equipement(data)

    async def update_equipement(
        self, equipement_id: int, data: EquipementUpdate, user: UserRead
    ) -> EquipementRead:
        self._ensure_admin(user)
        item = await self._repo.update_equipement(equipement_id, data)
        if item is None:
            raise NotFoundException("Equipment not found")
        return item

    async def delete_equipement(self, equipement_id: int, user: UserRead) -> None:
        self._ensure_admin(user)
        if not await self._repo.delete_equipement(equipement_id):
            raise NotFoundException("Equipment not found")

    async def list_ressources(
        self, categorie: CategorieRessource | None = None, search: str | None = None
    ) -> list[RessourceRead]:
        term = search.strip().casefold() if search else ""
        return [
            item
            for item in await self._repo.list_ressources()
            if (categorie is None or item.categorie == categorie)
            and (
                not term
                or term in f"{item.titre} {item.description} {item.contenu or ''}".casefold()
            )
        ]

    async def get_ressource(self, ressource_id: int) -> RessourceRead:
        item = await self._repo.get_ressource(ressource_id)
        if item is None:
            raise NotFoundException("Digital resource not found")
        return item

    async def create_ressource(self, data: RessourceCreate, user: UserRead) -> RessourceRead:
        self._ensure_admin(user)
        return await self._repo.create_ressource(data)

    async def update_ressource(
        self, ressource_id: int, data: RessourceUpdate, user: UserRead
    ) -> RessourceRead:
        self._ensure_admin(user)
        item = await self._repo.update_ressource(ressource_id, data)
        if item is None:
            raise NotFoundException("Digital resource not found")
        return item

    async def delete_ressource(self, ressource_id: int, user: UserRead) -> None:
        self._ensure_admin(user)
        if not await self._repo.delete_ressource(ressource_id):
            raise NotFoundException("Digital resource not found")

    async def list_creneaux_reserves(self, equipement_id: int) -> list[Creneau]:
        await self.get_equipement(equipement_id)
        items = await self._repo.list_reservations(
            equipement_id=equipement_id, statut=StatutReservation.CONFIRMEE
        )
        # The public calendar exposes no applicant identifier, reason or admin message.
        return sorted(
            [
                Creneau(debut=item.debut, fin=item.fin)
                for item in items
                if item.fin > datetime.now(UTC)
            ],
            key=lambda item: item.debut,
        )

    async def create_reservation(self, data: ReservationCreate, user: UserRead) -> ReservationRead:
        return await self._repo.create_reservation(data, user_id=user.id_utilisateur)

    async def get_reservation(self, reservation_id: int, user: UserRead) -> ReservationRead:
        item = await self._repo.get_reservation(reservation_id)
        if item is None:
            raise NotFoundException("Reservation not found")
        self._ensure_owner_or_admin(item, user)
        return item

    async def list_my_reservations(self, user: UserRead) -> list[ReservationRead]:
        return await self._repo.list_reservations(user_id=user.id_utilisateur)

    async def list_reservations(
        self,
        user: UserRead,
        equipement_id: int | None = None,
        statut: StatutReservation | None = None,
    ) -> list[ReservationRead]:
        self._ensure_admin(user)
        return await self._repo.list_reservations(equipement_id=equipement_id, statut=statut)

    async def decide_reservation(
        self, reservation_id: int, decision: ReservationDecision, user: UserRead
    ) -> ReservationRead:
        self._ensure_admin(user)
        item = await self._repo.decide_reservation(reservation_id, decision)
        if item is None:
            raise NotFoundException("Reservation not found")
        return item

    async def cancel_reservation(self, reservation_id: int, user: UserRead) -> ReservationRead:
        await self.get_reservation(reservation_id, user)
        item = await self._repo.cancel_reservation(reservation_id)
        if item is None:  # pragma: no cover - defensive concurrent adapter deletion
            raise NotFoundException("Reservation not found")
        return item
