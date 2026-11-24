from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import get_current_user, get_demarche_service
from app.core.responses import APIResponse
from app.schemas.demarche import (
    DemarcheCreate,
    DemarcheRead,
    DemarcheUpdate,
    StatutDemarche,
    TypeDemarche,
)
from app.schemas.user import UserRead
from app.services.demarche_service import DemarcheService

router = APIRouter(prefix="/demarches", tags=["demarches"])


@router.get("", response_model=APIResponse[list[DemarcheRead]], status_code=status.HTTP_200_OK)
async def list_demarches(
    type_demarche: Annotated[TypeDemarche | None, Query()] = None,
    statut_demarche: Annotated[StatutDemarche | None, Query()] = None,
    current_user: UserRead = Depends(get_current_user),
    service: DemarcheService = Depends(get_demarche_service),
) -> APIResponse[list[DemarcheRead]]:
    """List the authenticated user's procedures ordered chronologically descending."""
    items = await service.list_demarches(
        current_user.id_utilisateur,
        type_demarche=type_demarche,
        statut_demarche=statut_demarche,
    )
    return APIResponse(data=items, message="Procedures retrieved successfully")


@router.get(
    "/{id_demarche}",
    response_model=APIResponse[DemarcheRead],
    status_code=status.HTTP_200_OK,
)
async def get_demarche(
    id_demarche: int,
    current_user: UserRead = Depends(get_current_user),
    service: DemarcheService = Depends(get_demarche_service),
) -> APIResponse[DemarcheRead]:
    """Retrieve a single procedure belonging to the authenticated user."""
    item = await service.get_demarche(id_demarche, current_user)
    return APIResponse(data=item, message="Procedure retrieved successfully")


@router.post("", response_model=APIResponse[DemarcheRead], status_code=status.HTTP_201_CREATED)
async def create_demarche(
    demarche_in: DemarcheCreate,
    current_user: UserRead = Depends(get_current_user),
    service: DemarcheService = Depends(get_demarche_service),
) -> APIResponse[DemarcheRead]:
    """Create a new procedure tracking entry for the authenticated user."""
    created = await service.create_demarche(current_user.id_utilisateur, demarche_in)
    return APIResponse(data=created, message="Procedure created successfully")


@router.patch(
    "/{id_demarche}",
    response_model=APIResponse[DemarcheRead],
    status_code=status.HTTP_200_OK,
)
async def update_demarche_status(
    id_demarche: int,
    demarche_in: DemarcheUpdate,
    current_user: UserRead = Depends(get_current_user),
    service: DemarcheService = Depends(get_demarche_service),
) -> APIResponse[DemarcheRead]:
    """Update the status of a procedure (owner or administrator only)."""
    updated = await service.update_demarche_status(id_demarche, demarche_in, current_user)
    return APIResponse(data=updated, message="Procedure updated successfully")
