from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, status

from app.api.deps import get_current_user, get_formation_service
from app.core.responses import APIResponse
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
from app.schemas.user import UserRead
from app.services.formation_service import FormationService

router = APIRouter(prefix="/formations", tags=["formations"])
FormationId = Annotated[int, Path(gt=0)]


@router.get("", response_model=APIResponse[list[FormationRead]])
async def list_formations(
    categorie: Annotated[CategorieFormation | None, Query()] = None,
    search: Annotated[str | None, Query(max_length=150)] = None,
    service: FormationService = Depends(get_formation_service),
) -> APIResponse[list[FormationRead]]:
    """Browse the public catalogue, including modules and workshops."""
    formations = await service.list_formations(categorie=categorie, search=search)
    return APIResponse(data=formations, message="Formations retrieved successfully")


# Declare this static path before /{formation_id} so it is not parsed as an integer ID.
@router.get("/preinscriptions", response_model=APIResponse[list[PreinscriptionAdminRead]])
async def list_preinscriptions(
    formation_id: Annotated[int | None, Query(gt=0)] = None,
    statut: Annotated[StatutPreinscription | None, Query()] = None,
    current_user: UserRead = Depends(get_current_user),
    service: FormationService = Depends(get_formation_service),
) -> APIResponse[list[PreinscriptionAdminRead]]:
    """Retrieve expressions of interest for the administration interface (admin only)."""
    preinscriptions = await service.list_preinscriptions(current_user, formation_id, statut)
    return APIResponse(data=preinscriptions, message="Preinscriptions retrieved successfully")


@router.patch(
    "/preinscriptions/{preinscription_id}",
    response_model=APIResponse[PreinscriptionAdminRead],
)
async def update_preinscription(
    preinscription_id: Annotated[int, Path(gt=0)],
    preinscription_in: PreinscriptionUpdate,
    current_user: UserRead = Depends(get_current_user),
    service: FormationService = Depends(get_formation_service),
) -> APIResponse[PreinscriptionAdminRead]:
    """Update a request's status and internal note (admin only)."""
    preinscription = await service.update_preinscription(
        preinscription_id, preinscription_in, current_user
    )
    return APIResponse(data=preinscription, message="Preinscription updated successfully")


@router.get("/{formation_id}", response_model=APIResponse[FormationRead])
async def get_formation(
    formation_id: FormationId,
    service: FormationService = Depends(get_formation_service),
) -> APIResponse[FormationRead]:
    """Read a public formation detail."""
    formation = await service.get_formation(formation_id)
    return APIResponse(data=formation, message="Formation retrieved successfully")


@router.post("", response_model=APIResponse[FormationRead], status_code=status.HTTP_201_CREATED)
async def create_formation(
    formation_in: FormationCreate,
    current_user: UserRead = Depends(get_current_user),
    service: FormationService = Depends(get_formation_service),
) -> APIResponse[FormationRead]:
    """Create a formation (admin only)."""
    formation = await service.create_formation(formation_in, current_user)
    return APIResponse(data=formation, message="Formation created successfully")


@router.patch("/{formation_id}", response_model=APIResponse[FormationRead])
async def update_formation(
    formation_id: FormationId,
    formation_in: FormationUpdate,
    current_user: UserRead = Depends(get_current_user),
    service: FormationService = Depends(get_formation_service),
) -> APIResponse[FormationRead]:
    """Partially update a formation (admin only)."""
    formation = await service.update_formation(formation_id, formation_in, current_user)
    return APIResponse(data=formation, message="Formation updated successfully")


@router.delete("/{formation_id}", response_model=APIResponse[None])
async def delete_formation(
    formation_id: FormationId,
    current_user: UserRead = Depends(get_current_user),
    service: FormationService = Depends(get_formation_service),
) -> APIResponse[None]:
    """Delete a formation without preinscriptions (admin only)."""
    await service.delete_formation(formation_id, current_user)
    return APIResponse(data=None, message="Formation deleted successfully")


@router.post(
    "/{formation_id}/preinscriptions",
    response_model=APIResponse[PreinscriptionRead],
    status_code=status.HTTP_201_CREATED,
)
async def create_preinscription(
    formation_id: FormationId,
    preinscription_in: PreinscriptionCreate,
    current_user: UserRead = Depends(get_current_user),
    service: FormationService = Depends(get_formation_service),
) -> APIResponse[PreinscriptionRead]:
    """Submit interest for the authenticated account; this does not confirm admission."""
    preinscription = await service.create_preinscription(
        formation_id, preinscription_in, current_user
    )
    return APIResponse(data=preinscription, message="Preinscription received successfully")


@router.get("/{formation_id}/ma-preinscription", response_model=APIResponse[PreinscriptionRead])
async def get_my_preinscription(
    formation_id: FormationId,
    current_user: UserRead = Depends(get_current_user),
    service: FormationService = Depends(get_formation_service),
) -> APIResponse[PreinscriptionRead]:
    """Retrieve the account's request for the selected formation, or null when absent."""
    preinscription = await service.get_my_preinscription(formation_id, current_user)
    return APIResponse(data=preinscription, message="Your preinscription retrieved successfully")


@router.delete("/{formation_id}/ma-preinscription", response_model=APIResponse[PreinscriptionRead])
async def withdraw_preinscription(
    formation_id: FormationId,
    current_user: UserRead = Depends(get_current_user),
    service: FormationService = Depends(get_formation_service),
) -> APIResponse[PreinscriptionRead]:
    """Withdraw the authenticated account's pending request, preserving its history."""
    preinscription = await service.withdraw_preinscription(formation_id, current_user)
    return APIResponse(data=preinscription, message="Preinscription withdrawn successfully")
