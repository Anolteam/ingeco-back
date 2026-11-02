from abc import ABC, abstractmethod
from typing import List, Optional
from app.schemas.project import ProjectRead, ProjectCreate, ProjectUpdate


class IProjectRepository(ABC):
    @abstractmethod
    async def list_all(self) -> List[ProjectRead]:
        pass

    @abstractmethod
    async def get_by_id(self, project_id: str) -> Optional[ProjectRead]:
        pass

    @abstractmethod
    async def create(self, project_in: ProjectCreate) -> ProjectRead:
        pass

    @abstractmethod
    async def update(self, project_id: str, project_in: ProjectUpdate) -> Optional[ProjectRead]:
        pass

    @abstractmethod
    async def delete(self, project_id: str) -> bool:
        pass
