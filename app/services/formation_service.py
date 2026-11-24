from app.core.exceptions import ForbiddenException, NotFoundException
from app.repositories.formation_repository import IFormationRepository
from app.schemas.formation import (
    CategorieFormation,
    FormationCreate,
    FormationRead,
    FormationUpdate,
    PreinscriptionAdminRead,
    PreinscriptionCreate,
    PreinscriptionRead,
    PreinscriptionUpdate,
    StatutPreinscription,
)
from app.schemas.user import TypeProfil, UserRead


class FormationService:
    """Catalogue and preinscription use cases; a preinscription is not an admission."""

    def __init__(self, repository: IFormationRepository) -> None:
        self._repo = repository

    @staticmethod
    def _ensure_admin(current_user: UserRead) -> None:
        if current_user.type_profil != TypeProfil.ADMIN:
            raise ForbiddenException(
                "Only administrators can manage formations and preinscriptions"
            )

    async def list_formations(
        self, categorie: CategorieFormation | None = None, search: str | None = None
    ) -> list[FormationRead]:
        formations = await self._repo.list_all()
        search_filter = search.strip().casefold() if search else ""
        return [
            formation
            for formation in formations
            if (categorie is None or formation.categorie == categorie)
            and (
                not search_filter
                or search_filter
                in " ".join(
                    (formation.titre, formation.description, formation.objectifs)
                ).casefold()
            )
        ]

    async def get_formation(self, formation_id: int) -> FormationRead:
        formation = await self._repo.get_by_id(formation_id)
        if formation is None:
            raise NotFoundException(f"Formation with ID '{formation_id}' not found.")
        return formation

    async def create_formation(
        self, formation_in: FormationCreate, current_user: UserRead
    ) -> FormationRead:
        self._ensure_admin(current_user)
        return await self._repo.create(formation_in)

    async def update_formation(
        self, formation_id: int, formation_in: FormationUpdate, current_user: UserRead
    ) -> FormationRead:
        self._ensure_admin(current_user)
        formation = await self._repo.update(formation_id, formation_in)
        if formation is None:
            raise NotFoundException(f"Formation with ID '{formation_id}' not found.")
        return formation

    async def delete_formation(self, formation_id: int, current_user: UserRead) -> None:
        self._ensure_admin(current_user)
        if not await self._repo.delete(formation_id):
            raise NotFoundException(f"Formation with ID '{formation_id}' not found.")

    async def create_preinscription(
        self,
        formation_id: int,
        preinscription_in: PreinscriptionCreate,
        current_user: UserRead,
    ) -> PreinscriptionRead:
        await self.get_formation(formation_id)
        preinscription = await self._repo.create_preinscription(
            formation_id, preinscription_in, user_id=current_user.id_utilisateur
        )
        return PreinscriptionRead.model_validate(
            preinscription.model_dump(exclude={"note_interne"})
        )

    async def list_preinscriptions(
        self,
        current_user: UserRead,
        formation_id: int | None = None,
        statut: StatutPreinscription | None = None,
    ) -> list[PreinscriptionAdminRead]:
        self._ensure_admin(current_user)
        if formation_id is not None:
            await self.get_formation(formation_id)
        return await self._repo.list_preinscriptions(formation_id, statut)

    async def get_my_preinscription(
        self, formation_id: int, current_user: UserRead
    ) -> PreinscriptionRead | None:
        await self.get_formation(formation_id)
        preinscription = await self._repo.get_user_preinscription(
            formation_id, current_user.id_utilisateur
        )
        if preinscription is None:
            return None
        return PreinscriptionRead.model_validate(
            preinscription.model_dump(exclude={"note_interne"})
        )

    async def withdraw_preinscription(
        self, formation_id: int, current_user: UserRead
    ) -> PreinscriptionRead:
        await self.get_formation(formation_id)
        preinscription = await self._repo.withdraw_preinscription(
            formation_id, current_user.id_utilisateur
        )
        if preinscription is None:
            raise NotFoundException("No preinscription found for this account and formation")
        return PreinscriptionRead.model_validate(
            preinscription.model_dump(exclude={"note_interne"})
        )

    async def update_preinscription(
        self,
        preinscription_id: int,
        preinscription_in: PreinscriptionUpdate,
        current_user: UserRead,
    ) -> PreinscriptionAdminRead:
        self._ensure_admin(current_user)
        preinscription = await self._repo.update_preinscription(
            preinscription_id, preinscription_in
        )
        if preinscription is None:
            raise NotFoundException(f"Preinscription with ID '{preinscription_id}' not found.")
        return preinscription
