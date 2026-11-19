from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.exceptions import UnauthorizedException
from app.repositories.formation_repository import IFormationRepository
from app.repositories.memory_formation_repository import get_formation_repository
from app.repositories.memory_offer_repository import get_offer_repository
from app.repositories.memory_project_repository import get_project_repository
from app.repositories.memory_user_repository import get_user_repository
from app.repositories.offer_repository import IOfferRepository
from app.repositories.project_repository import IProjectRepository
from app.repositories.user_repository import IUserRepository
from app.schemas.user import UserRead
from app.services.auth_service import AuthService
from app.services.formation_service import FormationService
from app.services.offer_service import OfferService
from app.services.project_service import ProjectService

bearer_scheme = HTTPBearer(auto_error=False)


def get_formation_service(
    repo: IFormationRepository = Depends(get_formation_repository),
) -> FormationService:
    return FormationService(repository=repo)


def get_project_service(
    repo: IProjectRepository = Depends(get_project_repository),
) -> ProjectService:
    return ProjectService(repository=repo)


def get_offer_service(
    repo: IOfferRepository = Depends(get_offer_repository),
) -> OfferService:
    return OfferService(repository=repo)


def get_auth_service(
    repo: IUserRepository = Depends(get_user_repository),
) -> AuthService:
    return AuthService(repository=repo)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    service: AuthService = Depends(get_auth_service),
) -> UserRead:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise UnauthorizedException("Missing or invalid authentication credentials")
    return await service.get_current_user(credentials.credentials)
