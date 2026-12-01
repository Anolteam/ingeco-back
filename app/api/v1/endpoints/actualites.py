from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import get_actualite_service, get_current_user
from app.core.responses import APIResponse
from app.schemas.actualite import (
    ActualiteCreate,
    ActualiteRead,
    ActualiteUpdate,
    CategorieActualite,
)
from app.schemas.user import UserRead
from app.services.actualite_service import ActualiteService

router = APIRouter(prefix="/actualites", tags=["actualites"])


@router.get("", response_model=APIResponse[list[ActualiteRead]])
async def list_actualites(
    categorie: Annotated[CategorieActualite | None, Query()] = None,
    search: Annotated[str | None, Query(max_length=100)] = None,
    service: ActualiteService = Depends(get_actualite_service),
) -> APIResponse[list[ActualiteRead]]:
    """List news articles, most recent first."""
    items = await service.list_actualites(categorie=categorie, search=search)
    return APIResponse(data=items, message="News retrieved successfully")


@router.get("/{id_actualite}", response_model=APIResponse[ActualiteRead])
async def get_actualite(
    id_actualite: int,
    service: ActualiteService = Depends(get_actualite_service),
) -> APIResponse[ActualiteRead]:
    """Retrieve a single news article."""
    item = await service.get_actualite(id_actualite)
    return APIResponse(data=item, message="News article retrieved successfully")


@router.post("", response_model=APIResponse[ActualiteRead], status_code=status.HTTP_201_CREATED)
async def create_actualite(
    actualite_in: ActualiteCreate,
    current_user: UserRead = Depends(get_current_user),
    service: ActualiteService = Depends(get_actualite_service),
) -> APIResponse[ActualiteRead]:
    """Publish a news article (partenaire or admin only)."""
    created = await service.create_actualite(actualite_in, current_user)
    return APIResponse(data=created, message="News article created successfully")


@router.patch("/{id_actualite}", response_model=APIResponse[ActualiteRead])
async def update_actualite(
    id_actualite: int,
    actualite_in: ActualiteUpdate,
    current_user: UserRead = Depends(get_current_user),
    service: ActualiteService = Depends(get_actualite_service),
) -> APIResponse[ActualiteRead]:
    """Partially update a news article (admin or author only)."""
    updated = await service.update_actualite(id_actualite, actualite_in, current_user)
    return APIResponse(data=updated, message="News article updated successfully")


@router.delete("/{id_actualite}", response_model=APIResponse[None])
async def delete_actualite(
    id_actualite: int,
    current_user: UserRead = Depends(get_current_user),
    service: ActualiteService = Depends(get_actualite_service),
) -> APIResponse[None]:
    """Delete a news article (admin or author only)."""
    await service.delete_actualite(id_actualite, current_user)
    return APIResponse(data=None, message="News article deleted successfully")
