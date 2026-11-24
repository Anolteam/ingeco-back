from app.core.exceptions import ForbiddenException, NotFoundException
from app.repositories.demarche_repository import IDemarcheRepository
from app.schemas.demarche import (
    DemarcheCreate,
    DemarcheRead,
    DemarcheUpdate,
    StatutDemarche,
    TypeDemarche,
)
from app.schemas.user import TypeProfil, UserRead

_ADMIN_ONLY_STATUSES = frozenset({StatutDemarche.VALIDEE, StatutDemarche.REJETEE})


class DemarcheService:
    """Application use cases and ownership/admin access control for user démarches."""

    def __init__(self, repository: IDemarcheRepository) -> None:
        self._repo = repository

    async def list_demarches(
        self,
        user_id: int,
        type_demarche: TypeDemarche | None = None,
        statut_demarche: StatutDemarche | None = None,
    ) -> list[DemarcheRead]:
        return await self._repo.list_by_user(
            user_id,
            type_demarche=type_demarche,
            statut_demarche=statut_demarche,
        )

    async def get_demarche(self, demarche_id: int, current_user: UserRead) -> DemarcheRead:
        demarche = await self._repo.get_by_id(demarche_id)
        if demarche is None:
            raise NotFoundException(f"Demarche with ID '{demarche_id}' not found.")
        if demarche.id_utilisateur != current_user.id_utilisateur:
            raise ForbiddenException("You do not have permission to access this demarche.")
        return demarche

    async def create_demarche(self, user_id: int, demarche_in: DemarcheCreate) -> DemarcheRead:
        return await self._repo.create(user_id, demarche_in)

    async def update_demarche_status(
        self,
        demarche_id: int,
        demarche_in: DemarcheUpdate,
        current_user: UserRead,
    ) -> DemarcheRead:
        existing = await self._repo.get_by_id(demarche_id)
        if existing is None:
            raise NotFoundException(f"Demarche with ID '{demarche_id}' not found.")

        is_owner = existing.id_utilisateur == current_user.id_utilisateur
        is_admin = current_user.type_profil == TypeProfil.ADMIN
        if not is_owner and not is_admin:
            raise ForbiddenException(
                "Only the owner or an administrator can update this demarche status."
            )
        if not is_admin and demarche_in.statut_demarche in _ADMIN_ONLY_STATUSES:
            raise ForbiddenException("Only an administrator can validate or reject a demarche.")

        updated = await self._repo.update_status(demarche_id, demarche_in.statut_demarche)
        if updated is None:  # pragma: no cover - defensive guard
            raise NotFoundException(f"Demarche with ID '{demarche_id}' not found.")
        return updated
