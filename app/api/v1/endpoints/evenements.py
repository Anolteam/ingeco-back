from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import get_current_user, get_evenement_service
from app.core.responses import APIResponse
from app.schemas.evenement import (
    EvenementCreate,
    EvenementFilters,
    EvenementRead,
    EvenementUpdate,
    InscriptionRead,
)
from app.schemas.user import UserRead
from app.services.evenement_service import EvenementService

router = APIRouter(prefix="/evenements", tags=["agenda"])


@router.get("", response_model=APIResponse[list[EvenementRead]])
async def list_evenements(
    filters: Annotated[EvenementFilters, Query()],
    service: EvenementService = Depends(get_evenement_service),
) -> APIResponse[list[EvenementRead]]:
    """List agenda events ordered by start date, with optional filters."""
    items = await service.list_evenements(filters)
    return APIResponse(data=items, message="Events retrieved successfully")


@router.get("/inscriptions", response_model=APIResponse[list[InscriptionRead]])
async def list_mes_inscriptions(
    current_user: UserRead = Depends(get_current_user),
    service: EvenementService = Depends(get_evenement_service),
) -> APIResponse[list[InscriptionRead]]:
    """List the authenticated user's event registrations (most recent first)."""
    items = await service.list_mes_inscriptions(current_user)
    return APIResponse(data=items, message="Registrations retrieved successfully")


@router.get("/{id_evenement}", response_model=APIResponse[EvenementRead])
async def get_evenement(
    id_evenement: int,
    service: EvenementService = Depends(get_evenement_service),
) -> APIResponse[EvenementRead]:
    """Retrieve a single agenda event."""
    item = await service.get_evenement(id_evenement)
    return APIResponse(data=item, message="Event retrieved successfully")


@router.post("", response_model=APIResponse[EvenementRead], status_code=status.HTTP_201_CREATED)
async def create_evenement(
    evenement_in: EvenementCreate,
    current_user: UserRead = Depends(get_current_user),
    service: EvenementService = Depends(get_evenement_service),
) -> APIResponse[EvenementRead]:
    """Publish a new agenda event (partenaire or admin only)."""
    created = await service.create_evenement(evenement_in, current_user)
    return APIResponse(data=created, message="Event created successfully")


@router.patch("/{id_evenement}", response_model=APIResponse[EvenementRead])
async def update_evenement(
    id_evenement: int,
    evenement_in: EvenementUpdate,
    current_user: UserRead = Depends(get_current_user),
    service: EvenementService = Depends(get_evenement_service),
) -> APIResponse[EvenementRead]:
    """Partially update an agenda event (admin or event creator only)."""
    updated = await service.update_evenement(id_evenement, evenement_in, current_user)
    return APIResponse(data=updated, message="Event updated successfully")


@router.delete("/{id_evenement}", response_model=APIResponse[None])
async def delete_evenement(
    id_evenement: int,
    current_user: UserRead = Depends(get_current_user),
    service: EvenementService = Depends(get_evenement_service),
) -> APIResponse[None]:
    """Delete an agenda event and its registrations (admin or event creator only)."""
    await service.delete_evenement(id_evenement, current_user)
    return APIResponse(data=None, message="Event deleted successfully")


@router.post(
    "/{id_evenement}/inscription",
    response_model=APIResponse[InscriptionRead],
    status_code=status.HTTP_201_CREATED,
)
async def inscrire(
    id_evenement: int,
    current_user: UserRead = Depends(get_current_user),
    service: EvenementService = Depends(get_evenement_service),
) -> APIResponse[InscriptionRead]:
    """Register the authenticated user to an event in one click."""
    inscription = await service.inscrire(id_evenement, current_user)
    return APIResponse(data=inscription, message="Registration confirmed")


@router.delete("/{id_evenement}/inscription", response_model=APIResponse[InscriptionRead])
async def annuler_inscription(
    id_evenement: int,
    current_user: UserRead = Depends(get_current_user),
    service: EvenementService = Depends(get_evenement_service),
) -> APIResponse[InscriptionRead]:
    """Cancel the authenticated user's registration to an event."""
    cancelled = await service.annuler_inscription(id_evenement, current_user)
    return APIResponse(data=cancelled, message="Registration cancelled")
