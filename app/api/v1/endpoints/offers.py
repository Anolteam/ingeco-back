from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import get_current_user, get_offer_service
from app.core.responses import APIResponse
from app.schemas.offer import OfferCreate, OfferRead, OfferUpdate, TypeContrat
from app.schemas.user import UserRead
from app.services.offer_service import OfferService

router = APIRouter(prefix="/offers", tags=["offers"])


@router.get("", response_model=APIResponse[list[OfferRead]])
async def list_offers(
    type_contrat: Annotated[TypeContrat | None, Query()] = None,
    localisation: Annotated[str | None, Query()] = None,
    search: Annotated[str | None, Query()] = None,
    service: OfferService = Depends(get_offer_service),
) -> APIResponse[list[OfferRead]]:
    """Retrieve all employment offers with optional filters."""
    offers = await service.list_offers(
        type_contrat=type_contrat,
        localisation=localisation,
        search=search,
    )
    return APIResponse(data=offers, message="Employment offers retrieved successfully")


@router.get("/{offer_id}", response_model=APIResponse[OfferRead])
async def get_offer(
    offer_id: int,
    service: OfferService = Depends(get_offer_service),
) -> APIResponse[OfferRead]:
    """Retrieve a single employment offer by ID."""
    offer = await service.get_offer(offer_id)
    return APIResponse(data=offer, message="Employment offer retrieved successfully")


@router.post("", response_model=APIResponse[OfferRead], status_code=status.HTTP_201_CREATED)
async def create_offer(
    offer_in: OfferCreate,
    current_user: UserRead = Depends(get_current_user),
    service: OfferService = Depends(get_offer_service),
) -> APIResponse[OfferRead]:
    """Create a new employment offer (partenaire or admin only)."""
    created = await service.create_offer(offer_in, current_user)
    return APIResponse(data=created, message="Employment offer created successfully")


@router.put("/{offer_id}", response_model=APIResponse[OfferRead])
async def update_offer(
    offer_id: int,
    offer_in: OfferUpdate,
    current_user: UserRead = Depends(get_current_user),
    service: OfferService = Depends(get_offer_service),
) -> APIResponse[OfferRead]:
    """Update an employment offer (admin or offer creator only)."""
    updated = await service.update_offer(offer_id, offer_in, current_user)
    return APIResponse(data=updated, message="Employment offer updated successfully")


@router.patch("/{offer_id}", response_model=APIResponse[OfferRead])
async def patch_offer(
    offer_id: int,
    offer_in: OfferUpdate,
    current_user: UserRead = Depends(get_current_user),
    service: OfferService = Depends(get_offer_service),
) -> APIResponse[OfferRead]:
    """Partially update an employment offer (admin or offer creator only)."""
    updated = await service.update_offer(offer_id, offer_in, current_user)
    return APIResponse(data=updated, message="Employment offer updated successfully")


@router.delete("/{offer_id}", response_model=APIResponse[None], status_code=status.HTTP_200_OK)
async def delete_offer(
    offer_id: int,
    current_user: UserRead = Depends(get_current_user),
    service: OfferService = Depends(get_offer_service),
) -> APIResponse[None]:
    """Delete an employment offer (admin or offer creator only)."""
    await service.delete_offer(offer_id, current_user)
    return APIResponse(data=None, message="Employment offer deleted successfully")
