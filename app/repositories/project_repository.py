from abc import ABC, abstractmethod

from app.schemas.project import ProjectCreate, ProjectRead, ProjectUpdate


class IProjectRepository(ABC):
    @abstractmethod
    async def list_all(self) -> list[ProjectRead]:
        pass

    @abstractmethod
    async def get_by_id(self, project_id: str) -> ProjectRead | None:
        pass

    @abstractmethod
    async def create(self, project_in: ProjectCreate) -> ProjectRead:
        pass

    @abstractmethod
    async def update(self, project_id: str, project_in: ProjectUpdate) -> ProjectRead | None:
        pass

    @abstractmethod
    async def delete(self, project_id: str) -> bool:
        pass
