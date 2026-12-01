from pydantic import ValidationError

from app.core.exceptions import ForbiddenException, NotFoundException, ValidationException
from app.repositories.actualite_repository import IActualiteRepository, merge_actualite_update
from app.schemas.actualite import (
    ActualiteCreate,
    ActualiteRead,
    ActualiteUpdate,
    CategorieActualite,
)
from app.schemas.user import TypeProfil, UserRead
from app.services.evenement_service import validation_details

_PUBLISHER_PROFILES = frozenset({TypeProfil.ADMIN, TypeProfil.PARTENAIRE})


class ActualiteService:
    """Use cases for the ecosystem news feed (articles, recruitment alerts, partner news)."""

    def __init__(self, repository: IActualiteRepository) -> None:
        self._repo = repository

    async def list_actualites(
        self,
        categorie: CategorieActualite | None = None,
        search: str | None = None,
    ) -> list[ActualiteRead]:
        needle = search.strip().lower() if search else ""
        return [
            a
            for a in await self._repo.list_all()
            if (categorie is None or a.categorie == categorie)
            and (not needle or needle in f"{a.titre} {a.contenu} {a.source or ''}".lower())
        ]

    async def get_actualite(self, actualite_id: int) -> ActualiteRead:
        actualite = await self._repo.get_by_id(actualite_id)
        if actualite is None:
            raise NotFoundException(f"News article with ID '{actualite_id}' not found.")
        return actualite

    @staticmethod
    def _ensure_can_modify(actualite: ActualiteRead, current_user: UserRead, action: str) -> None:
        is_admin = current_user.type_profil == TypeProfil.ADMIN
        is_creator = actualite.created_by == current_user.id_utilisateur
        if not is_admin and not is_creator:
            raise ForbiddenException(
                f"Only an administrator or the article author can {action} this news article."
            )

    async def create_actualite(
        self, actualite_in: ActualiteCreate, current_user: UserRead
    ) -> ActualiteRead:
        if current_user.type_profil not in _PUBLISHER_PROFILES:
            raise ForbiddenException(
                "Only administrators and partner structures can publish news articles."
            )
        return await self._repo.create(actualite_in, created_by=current_user.id_utilisateur)

    async def update_actualite(
        self,
        actualite_id: int,
        actualite_in: ActualiteUpdate,
        current_user: UserRead,
    ) -> ActualiteRead:
        existing = await self.get_actualite(actualite_id)
        self._ensure_can_modify(existing, current_user, action="modify")
        try:
            merge_actualite_update(existing, actualite_in)
        except ValidationError as exc:
            raise ValidationException(
                "Invalid news article update.", details=validation_details(exc)
            ) from exc
        updated = await self._repo.update(actualite_id, actualite_in)
        if updated is None:  # pragma: no cover - defensive guard
            raise NotFoundException(f"News article with ID '{actualite_id}' not found.")
        return updated

    async def delete_actualite(self, actualite_id: int, current_user: UserRead) -> None:
        existing = await self.get_actualite(actualite_id)
        self._ensure_can_modify(existing, current_user, action="delete")
        await self._repo.delete(actualite_id)
