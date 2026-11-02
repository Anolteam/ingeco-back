from typing import List
from app.repositories.project_repository import IProjectRepository
from app.schemas.project import ProjectCreate, ProjectRead, ProjectUpdate
from app.core.exceptions import NotFoundException


class ProjectService:
    def __init__(self, repository: IProjectRepository):
        self._repo = repository

    async def get_all_projects(self) -> List[ProjectRead]:
        return await self._repo.list_all()

    async def get_project(self, project_id: str) -> ProjectRead:
        project = await self._repo.get_by_id(project_id)
        if not project:
            raise NotFoundException(f"Project with ID '{project_id}' not found.")
        return project

    async def create_project(self, project_in: ProjectCreate) -> ProjectRead:
        return await self._repo.create(project_in)

    async def update_project(self, project_id: str, project_in: ProjectUpdate) -> ProjectRead:
        updated = await self._repo.update(project_id, project_in)
        if not updated:
            raise NotFoundException(f"Project with ID '{project_id}' not found.")
        return updated

    async def delete_project(self, project_id: str) -> None:
        deleted = await self._repo.delete(project_id)
        if not deleted:
            raise NotFoundException(f"Project with ID '{project_id}' not found.")
