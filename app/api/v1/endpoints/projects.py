from typing import List
from fastapi import APIRouter, Depends, status
from app.api.deps import get_project_service
from app.services.project_service import ProjectService
from app.schemas.project import ProjectCreate, ProjectRead, ProjectUpdate
from app.core.responses import APIResponse

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("", response_model=APIResponse[List[ProjectRead]])
async def list_projects(
    service: ProjectService = Depends(get_project_service),
):
    """Retrieve all projects."""
    projects = await service.get_all_projects()
    return APIResponse(data=projects, message="Projects retrieved successfully")


@router.get("/{project_id}", response_model=APIResponse[ProjectRead])
async def get_project(
    project_id: str,
    service: ProjectService = Depends(get_project_service),
):
    """Retrieve a single project by ID."""
    project = await service.get_project(project_id)
    return APIResponse(data=project, message="Project retrieved successfully")


@router.post("", response_model=APIResponse[ProjectRead], status_code=status.HTTP_201_CREATED)
async def create_project(
    project_in: ProjectCreate,
    service: ProjectService = Depends(get_project_service),
):
    """Create a new project."""
    created = await service.create_project(project_in)
    return APIResponse(data=created, message="Project created successfully")


@router.put("/{project_id}", response_model=APIResponse[ProjectRead])
async def update_project(
    project_id: str,
    project_in: ProjectUpdate,
    service: ProjectService = Depends(get_project_service),
):
    """Update an existing project."""
    updated = await service.update_project(project_id, project_in)
    return APIResponse(data=updated, message="Project updated successfully")


@router.delete("/{project_id}", response_model=APIResponse[None], status_code=status.HTTP_200_OK)
async def delete_project(
    project_id: str,
    service: ProjectService = Depends(get_project_service),
):
    """Delete a project."""
    await service.delete_project(project_id)
    return APIResponse(data=None, message="Project deleted successfully")
