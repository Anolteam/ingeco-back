from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, status

from app.api.deps import get_current_user, get_espace_numerique_service
from app.core.responses import APIResponse
from app.schemas.espace_numerique import (
    CategorieRessource,
    Creneau,
    EquipementCreate,
    EquipementRead,
    EquipementUpdate,
    ReservationCreate,
    ReservationDecision,
    ReservationRead,
    RessourceCreate,
    RessourceRead,
    RessourceUpdate,
    StatutReservation,
    TypeEquipement,
)
from app.schemas.user import UserRead
from app.services.espace_numerique_service import EspaceNumeriqueService

router = APIRouter(prefix="/espace-numerique", tags=["espace-numerique"])
Identifier = Annotated[int, Path(gt=0)]
WorkspaceService = Annotated[EspaceNumeriqueService, Depends(get_espace_numerique_service)]
CurrentUser = Annotated[UserRead, Depends(get_current_user)]


@router.get("/equipements", response_model=APIResponse[list[EquipementRead]])
async def list_equipements(
    service: WorkspaceService,
    type_equipement: Annotated[TypeEquipement | None, Query()] = None,
    disponible: Annotated[bool | None, Query()] = None,
    search: Annotated[str | None, Query(max_length=150)] = None,
) -> APIResponse[list[EquipementRead]]:
    """Browse workstations, rooms, printers and scanners without authentication."""
    items = await service.list_equipements(type_equipement, search, disponible)
    return APIResponse(data=items, message="Equipment retrieved successfully")


@router.get("/equipements/{equipement_id}", response_model=APIResponse[EquipementRead])
async def get_equipement(
    equipement_id: Identifier, service: WorkspaceService
) -> APIResponse[EquipementRead]:
    return APIResponse(data=await service.get_equipement(equipement_id))


@router.get(
    "/equipements/{equipement_id}/creneaux-reserves", response_model=APIResponse[list[Creneau]]
)
async def list_creneaux_reserves(
    equipement_id: Identifier, service: WorkspaceService
) -> APIResponse[list[Creneau]]:
    """Show confirmed occupied intervals without applicant information."""
    return APIResponse(data=await service.list_creneaux_reserves(equipement_id))


@router.post(
    "/equipements", response_model=APIResponse[EquipementRead], status_code=status.HTTP_201_CREATED
)
async def create_equipement(
    data: EquipementCreate, user: CurrentUser, service: WorkspaceService
) -> APIResponse[EquipementRead]:
    return APIResponse(
        data=await service.create_equipement(data, user), message="Equipment created"
    )


@router.patch("/equipements/{equipement_id}", response_model=APIResponse[EquipementRead])
async def update_equipement(
    equipement_id: Identifier, data: EquipementUpdate, user: CurrentUser, service: WorkspaceService
) -> APIResponse[EquipementRead]:
    return APIResponse(data=await service.update_equipement(equipement_id, data, user))


@router.delete("/equipements/{equipement_id}", response_model=APIResponse[None])
async def delete_equipement(
    equipement_id: Identifier, user: CurrentUser, service: WorkspaceService
) -> APIResponse[None]:
    await service.delete_equipement(equipement_id, user)
    return APIResponse(data=None, message="Equipment deleted")


@router.get("/ressources", response_model=APIResponse[list[RessourceRead]])
async def list_ressources(
    service: WorkspaceService,
    categorie: Annotated[CategorieRessource | None, Query()] = None,
    search: Annotated[str | None, Query(max_length=150)] = None,
) -> APIResponse[list[RessourceRead]]:
    """Browse office/creative tools, digital resources and AI introduction content."""
    return APIResponse(data=await service.list_ressources(categorie, search))


@router.get("/ressources/{ressource_id}", response_model=APIResponse[RessourceRead])
async def get_ressource(
    ressource_id: Identifier, service: WorkspaceService
) -> APIResponse[RessourceRead]:
    return APIResponse(data=await service.get_ressource(ressource_id))


@router.post(
    "/ressources", response_model=APIResponse[RessourceRead], status_code=status.HTTP_201_CREATED
)
async def create_ressource(
    data: RessourceCreate, user: CurrentUser, service: WorkspaceService
) -> APIResponse[RessourceRead]:
    return APIResponse(
        data=await service.create_ressource(data, user), message="Digital resource created"
    )


@router.patch("/ressources/{ressource_id}", response_model=APIResponse[RessourceRead])
async def update_ressource(
    ressource_id: Identifier, data: RessourceUpdate, user: CurrentUser, service: WorkspaceService
) -> APIResponse[RessourceRead]:
    return APIResponse(data=await service.update_ressource(ressource_id, data, user))


@router.delete("/ressources/{ressource_id}", response_model=APIResponse[None])
async def delete_ressource(
    ressource_id: Identifier, user: CurrentUser, service: WorkspaceService
) -> APIResponse[None]:
    await service.delete_ressource(ressource_id, user)
    return APIResponse(data=None, message="Digital resource deleted")


@router.post(
    "/reservations",
    response_model=APIResponse[ReservationRead],
    status_code=status.HTTP_201_CREATED,
)
async def create_reservation(
    data: ReservationCreate, user: CurrentUser, service: WorkspaceService
) -> APIResponse[ReservationRead]:
    """Request a future slot; a pending request does not guarantee a booking."""
    return APIResponse(
        data=await service.create_reservation(data, user), message="Reservation requested"
    )


@router.get("/reservations", response_model=APIResponse[list[ReservationRead]])
async def list_reservations(
    user: CurrentUser,
    service: WorkspaceService,
    equipement_id: Annotated[int | None, Query(gt=0)] = None,
    statut: Annotated[StatutReservation | None, Query()] = None,
) -> APIResponse[list[ReservationRead]]:
    """List requests for administration (admin only)."""
    return APIResponse(data=await service.list_reservations(user, equipement_id, statut))


# This static path must precede /reservations/{reservation_id}.
@router.get("/reservations/mes", response_model=APIResponse[list[ReservationRead]])
async def list_my_reservations(
    user: CurrentUser, service: WorkspaceService
) -> APIResponse[list[ReservationRead]]:
    """Retrieve only the reservations belonging to the connected account."""
    return APIResponse(data=await service.list_my_reservations(user))


@router.get("/reservations/{reservation_id}", response_model=APIResponse[ReservationRead])
async def get_reservation(
    reservation_id: Identifier, user: CurrentUser, service: WorkspaceService
) -> APIResponse[ReservationRead]:
    """Read a reservation (applicant or administrator)."""
    return APIResponse(data=await service.get_reservation(reservation_id, user))


@router.patch("/reservations/{reservation_id}", response_model=APIResponse[ReservationRead])
async def decide_reservation(
    reservation_id: Identifier,
    decision: ReservationDecision,
    user: CurrentUser,
    service: WorkspaceService,
) -> APIResponse[ReservationRead]:
    """Confirm or refuse a pending request (admin only); admin message is optional."""
    return APIResponse(data=await service.decide_reservation(reservation_id, decision, user))


@router.post(
    "/reservations/{reservation_id}/annulation", response_model=APIResponse[ReservationRead]
)
async def cancel_reservation(
    reservation_id: Identifier, user: CurrentUser, service: WorkspaceService
) -> APIResponse[ReservationRead]:
    """Cancel a request or confirmed booking (applicant or administrator)."""
    return APIResponse(data=await service.cancel_reservation(reservation_id, user))
