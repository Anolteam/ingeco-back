from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import get_current_user, get_role_request_service
from app.core.responses import APIResponse
from app.schemas.role_request import (
    RoleRequestCreate,
    RoleRequestDecision,
    RoleRequestRead,
    StatutRoleRequest,
)
from app.schemas.user import UserRead
from app.services.role_request_service import RoleRequestService

router = APIRouter(prefix="/role-requests", tags=["role-requests"])


@router.post(
    "",
    response_model=APIResponse[RoleRequestRead],
    status_code=status.HTTP_201_CREATED,
)
async def submit_role_request(
    payload: RoleRequestCreate,
    current_user: UserRead = Depends(get_current_user),
    service: RoleRequestService = Depends(get_role_request_service),
) -> APIResponse[RoleRequestRead]:
    """Submit a request from an usager profile to become chauffeur or partenaire."""
    created = await service.submit_request(payload, current_user)
    return APIResponse(data=created, message="Role upgrade request submitted successfully")


@router.get("/me", response_model=APIResponse[list[RoleRequestRead]])
async def list_my_role_requests(
    current_user: UserRead = Depends(get_current_user),
    service: RoleRequestService = Depends(get_role_request_service),
) -> APIResponse[list[RoleRequestRead]]:
    """List the authenticated user's submitted role-upgrade requests."""
    items = await service.list_my_requests(current_user)
    return APIResponse(data=items, message="User role requests retrieved successfully")


@router.get("", response_model=APIResponse[list[RoleRequestRead]])
async def list_all_role_requests(
    statut: Annotated[StatutRoleRequest | None, Query()] = None,
    current_user: UserRead = Depends(get_current_user),
    service: RoleRequestService = Depends(get_role_request_service),
) -> APIResponse[list[RoleRequestRead]]:
    """List all role-upgrade requests for moderation (moderateur or admin only)."""
    items = await service.list_all_requests(current_user, statut=statut)
    return APIResponse(data=items, message="Role requests retrieved successfully")


@router.patch("/{request_id}/decision", response_model=APIResponse[RoleRequestRead])
async def decide_role_request(
    request_id: int,
    decision: RoleRequestDecision,
    current_user: UserRead = Depends(get_current_user),
    service: RoleRequestService = Depends(get_role_request_service),
) -> APIResponse[RoleRequestRead]:
    """Approve or refuse a role-upgrade request (moderateur or admin only)."""
    updated = await service.decide_request(request_id, decision, current_user)
    return APIResponse(data=updated, message="Role request decision recorded successfully")
