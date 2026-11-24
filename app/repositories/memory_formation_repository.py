from datetime import UTC, datetime

from app.core.exceptions import ConflictException, NotFoundException
from app.repositories.formation_repository import IFormationRepository
from app.schemas.formation import (
    FormationCreate,
    FormationRead,
    FormationUpdate,
    PreinscriptionAdminRead,
    PreinscriptionCreate,
    PreinscriptionUpdate,
    StatutPreinscription,
)


class InMemoryFormationRepository(IFormationRepository):
    """Process-local prototype storage; all data is lost when the process restarts."""

    def __init__(self) -> None:
        self._formations: dict[int, FormationRead] = {}
        self._preinscriptions: dict[int, PreinscriptionAdminRead] = {}
        self._next_formation_id = 1
        self._next_preinscription_id = 1

    async def list_all(self) -> list[FormationRead]:
        return sorted(self._formations.values(), key=lambda item: item.id_formation, reverse=True)

    async def get_by_id(self, formation_id: int) -> FormationRead | None:
        return self._formations.get(formation_id)

    async def create(self, formation_in: FormationCreate) -> FormationRead:
        now = datetime.now(UTC)
        formation = FormationRead(
            **formation_in.model_dump(),
            id_formation=self._next_formation_id,
            created_at=now,
            updated_at=now,
        )
        self._formations[formation.id_formation] = formation
        self._next_formation_id += 1
        return formation

    async def update(
        self, formation_id: int, formation_in: FormationUpdate
    ) -> FormationRead | None:
        existing = self._formations.get(formation_id)
        if existing is None:
            return None
        updated = FormationRead.model_validate(
            {
                **existing.model_dump(),
                **formation_in.model_dump(exclude_unset=True),
                "updated_at": datetime.now(UTC),
            }
        )
        self._formations[formation_id] = updated
        return updated

    async def delete(self, formation_id: int) -> bool:
        if any(item.id_formation == formation_id for item in self._preinscriptions.values()):
            raise ConflictException("Cannot delete a formation with existing preinscriptions")
        return self._formations.pop(formation_id, None) is not None

    async def create_preinscription(
        self, formation_id: int, preinscription_in: PreinscriptionCreate, user_id: int
    ) -> PreinscriptionAdminRead:
        if formation_id not in self._formations:
            raise NotFoundException(f"Formation with ID '{formation_id}' not found.")
        if any(
            item.id_formation == formation_id
            and item.id_utilisateur == user_id
            and item.statut != StatutPreinscription.RETIREE
            for item in self._preinscriptions.values()
        ):
            raise ConflictException(
                "A preinscription already exists for this account and formation"
            )
        now = datetime.now(UTC)
        preinscription = PreinscriptionAdminRead(
            **preinscription_in.model_dump(),
            id_preinscription=self._next_preinscription_id,
            id_formation=formation_id,
            id_utilisateur=user_id,
            created_at=now,
            updated_at=now,
        )
        self._preinscriptions[preinscription.id_preinscription] = preinscription
        self._next_preinscription_id += 1
        return preinscription

    async def get_user_preinscription(
        self, formation_id: int, user_id: int
    ) -> PreinscriptionAdminRead | None:
        return max(
            (
                item
                for item in self._preinscriptions.values()
                if item.id_formation == formation_id and item.id_utilisateur == user_id
            ),
            key=lambda item: item.id_preinscription,
            default=None,
        )

    async def withdraw_preinscription(
        self, formation_id: int, user_id: int
    ) -> PreinscriptionAdminRead | None:
        existing = await self.get_user_preinscription(formation_id, user_id)
        if existing is None or existing.statut == StatutPreinscription.RETIREE:
            return existing
        if existing.statut not in (StatutPreinscription.NOUVELLE, StatutPreinscription.EN_COURS):
            raise ConflictException("Only a new or in-progress preinscription can be withdrawn")
        withdrawn = existing.model_copy(
            update={"statut": StatutPreinscription.RETIREE, "updated_at": datetime.now(UTC)}
        )
        self._preinscriptions[existing.id_preinscription] = withdrawn
        return withdrawn

    async def list_preinscriptions(
        self,
        formation_id: int | None = None,
        statut: StatutPreinscription | None = None,
    ) -> list[PreinscriptionAdminRead]:
        return sorted(
            (
                item
                for item in self._preinscriptions.values()
                if (formation_id is None or item.id_formation == formation_id)
                and (statut is None or item.statut == statut)
            ),
            key=lambda item: item.id_preinscription,
            reverse=True,
        )

    async def update_preinscription(
        self, preinscription_id: int, preinscription_in: PreinscriptionUpdate
    ) -> PreinscriptionAdminRead | None:
        existing = self._preinscriptions.get(preinscription_id)
        if existing is None:
            return None
        if (
            existing.statut == StatutPreinscription.RETIREE
            and "statut" in preinscription_in.model_fields_set
        ):
            raise ConflictException("The status of a withdrawn preinscription cannot be changed")
        updated = PreinscriptionAdminRead.model_validate(
            {
                **existing.model_dump(),
                **preinscription_in.model_dump(exclude_unset=True),
                "updated_at": datetime.now(UTC),
            }
        )
        self._preinscriptions[preinscription_id] = updated
        return updated


_global_formation_repo = InMemoryFormationRepository()


def get_formation_repository() -> IFormationRepository:
    return _global_formation_repo
