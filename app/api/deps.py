from fastapi import Depends
from app.repositories.project_repository import IProjectRepository
from app.repositories.memory_project_repository import get_project_repository
from app.services.project_service import ProjectService


def get_project_service(
    repo: IProjectRepository = Depends(get_project_repository),
) -> ProjectService:
    return ProjectService(repository=repo)
