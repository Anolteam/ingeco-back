from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.exceptions import UnauthorizedException
from app.repositories.formation_repository import IFormationRepository
from app.repositories.memory_formation_repository import get_formation_repository
from app.repositories.demarche_repository import IDemarcheRepository
from app.repositories.favori_repository import IFavoriRepository
from app.repositories.memory_demarche_repository import get_demarche_repository
from app.repositories.memory_favori_repository import get_favori_repository
from app.repositories.memory_offer_repository import get_offer_repository
from app.repositories.memory_project_repository import get_project_repository
from app.repositories.memory_user_repository import get_user_repository
from app.repositories.offer_repository import IOfferRepository
from app.repositories.project_repository import IProjectRepository
from app.repositories.user_repository import IUserRepository
from app.schemas.user import UserRead
from app.services.auth_service import AuthService
from app.services.formation_service import FormationService
from app.services.demarche_service import DemarcheService
from app.services.favori_service import FavoriService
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


def get_favori_service(
    repo: IFavoriRepository = Depends(get_favori_repository),
) -> FavoriService:
    return FavoriService(repository=repo)


def get_demarche_service(
    repo: IDemarcheRepository = Depends(get_demarche_repository),
) -> DemarcheService:
    return DemarcheService(repository=repo)


def get_auth_service(
    repo: IUserRepository = Depends(get_user_repository),
    favori_repo: IFavoriRepository = Depends(get_favori_repository),
    demarche_repo: IDemarcheRepository = Depends(get_demarche_repository),
) -> AuthService:
    return AuthService(
        repository=repo,
        favori_repo=favori_repo,
        demarche_repo=demarche_repo,
    )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    service: AuthService = Depends(get_auth_service),
) -> UserRead:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise UnauthorizedException("Missing or invalid authentication credentials")
    return await service.get_current_user(credentials.credentials)
