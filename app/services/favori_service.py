from app.core.exceptions import ConflictException, ForbiddenException, NotFoundException
from app.repositories.favori_repository import IFavoriRepository
from app.schemas.favori import FavoriCreate, FavoriRead, TypeEntiteFavori
from app.schemas.user import UserRead


class FavoriService:
    """Application use cases and ownership enforcement for user favorites."""

    def __init__(self, repository: IFavoriRepository) -> None:
        self._repo = repository

    async def list_favoris(
        self,
        user_id: int,
        type_entite: TypeEntiteFavori | None = None,
    ) -> list[FavoriRead]:
        return await self._repo.list_by_user(user_id, type_entite=type_entite)

    async def add_favori(self, user_id: int, favori_in: FavoriCreate) -> FavoriRead:
        if await self._repo.exists(user_id, favori_in.type_entite, favori_in.id_entite):
            raise ConflictException("Favorite already exists")
        return await self._repo.create(user_id, favori_in)

    async def remove_favori(self, favori_id: int, current_user: UserRead) -> None:
        existing = await self._repo.get_by_id(favori_id)
        if existing is None:
            raise NotFoundException(f"Favorite with ID '{favori_id}' not found.")
        if existing.id_utilisateur != current_user.id_utilisateur:
            raise ForbiddenException("You do not have permission to delete this favorite.")
        await self._repo.delete(favori_id)
