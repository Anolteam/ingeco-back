from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import get_current_user, get_favori_service
from app.core.responses import APIResponse
from app.schemas.favori import FavoriCreate, FavoriRead, TypeEntiteFavori
from app.schemas.user import UserRead
from app.services.favori_service import FavoriService

router = APIRouter(prefix="/favoris", tags=["favoris"])


@router.get("", response_model=APIResponse[list[FavoriRead]], status_code=status.HTTP_200_OK)
async def list_favoris(
    type_entite: Annotated[TypeEntiteFavori | None, Query()] = None,
    current_user: UserRead = Depends(get_current_user),
    service: FavoriService = Depends(get_favori_service),
) -> APIResponse[list[FavoriRead]]:
    """Retrieve the authenticated user's favorites, optionally filtered by entity type."""
    favoris = await service.list_favoris(current_user.id_utilisateur, type_entite=type_entite)
    return APIResponse(data=favoris, message="Favorites retrieved successfully")


@router.post("", response_model=APIResponse[FavoriRead], status_code=status.HTTP_201_CREATED)
async def add_favori(
    favori_in: FavoriCreate,
    current_user: UserRead = Depends(get_current_user),
    service: FavoriService = Depends(get_favori_service),
) -> APIResponse[FavoriRead]:
    """Bookmark an entity in the authenticated user's favorites."""
    created = await service.add_favori(current_user.id_utilisateur, favori_in)
    return APIResponse(data=created, message="Favorite added successfully")


@router.delete(
    "/{id_favori}",
    response_model=APIResponse[None],
    status_code=status.HTTP_200_OK,
)
async def remove_favori(
    id_favori: int,
    current_user: UserRead = Depends(get_current_user),
    service: FavoriService = Depends(get_favori_service),
) -> APIResponse[None]:
    """Remove an entity from the authenticated user's favorites."""
    await service.remove_favori(id_favori, current_user)
    return APIResponse(data=None, message="Favorite deleted successfully")
