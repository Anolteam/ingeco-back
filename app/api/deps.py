from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.exceptions import UnauthorizedException
from app.repositories.actualite_repository import IActualiteRepository
from app.repositories.demarche_repository import IDemarcheRepository
from app.repositories.espace_numerique_repository import IEspaceNumeriqueRepository
from app.repositories.evenement_repository import IEvenementRepository
from app.repositories.favori_repository import IFavoriRepository
from app.repositories.formation_repository import IFormationRepository
from app.repositories.inscription_repository import IInscriptionRepository
from app.repositories.memory_actualite_repository import get_actualite_repository
from app.repositories.memory_demarche_repository import get_demarche_repository
from app.repositories.memory_espace_numerique_repository import get_espace_numerique_repository
from app.repositories.memory_evenement_repository import get_evenement_repository
from app.repositories.memory_favori_repository import get_favori_repository
from app.repositories.memory_formation_repository import get_formation_repository
from app.repositories.memory_inscription_repository import get_inscription_repository
from app.repositories.memory_mobilite_catalog_repository import get_mobilite_catalog_repository
from app.repositories.memory_mobilite_transport_repository import get_mobilite_transport_repository
from app.repositories.memory_offer_repository import get_offer_repository
from app.repositories.memory_project_repository import get_project_repository
from app.repositories.memory_user_repository import get_user_repository
from app.repositories.mobilite_catalog_repository import IMobiliteCatalogRepository
from app.repositories.mobilite_transport_repository import IMobiliteTransportRepository
from app.repositories.offer_repository import IOfferRepository
from app.repositories.project_repository import IProjectRepository
from app.repositories.role_request_repository import (
    IRoleRequestRepository,
    get_role_request_repository,
)
from app.repositories.routing_gateway import IRoutingGateway, get_routing_gateway
from app.repositories.user_repository import IUserRepository
from app.schemas.user import UserRead
from app.services.actualite_service import ActualiteService
from app.services.auth_service import AuthService
from app.services.demarche_service import DemarcheService
from app.services.espace_numerique_service import EspaceNumeriqueService
from app.services.evenement_service import EvenementService
from app.services.favori_service import FavoriService
from app.services.formation_service import FormationService
from app.services.mobilite_catalog_service import MobiliteCatalogService
from app.services.mobilite_transport_service import MobiliteTransportService
from app.services.oauth_service import OAuthService
from app.services.offer_service import OfferService
from app.services.project_service import ProjectService
from app.services.ride_tracking_hub import RideTrackingHub, get_ride_tracking_hub
from app.services.role_request_service import RoleRequestService

bearer_scheme = HTTPBearer(auto_error=False)


def get_espace_numerique_service(
    repo: IEspaceNumeriqueRepository = Depends(get_espace_numerique_repository),
) -> EspaceNumeriqueService:
    return EspaceNumeriqueService(repository=repo)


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


def get_evenement_service(
    repo: IEvenementRepository = Depends(get_evenement_repository),
    inscription_repo: IInscriptionRepository = Depends(get_inscription_repository),
    demarche_repo: IDemarcheRepository = Depends(get_demarche_repository),
) -> EvenementService:
    return EvenementService(
        repository=repo,
        inscription_repository=inscription_repo,
        demarche_repository=demarche_repo,
    )


def get_actualite_service(
    repo: IActualiteRepository = Depends(get_actualite_repository),
) -> ActualiteService:
    return ActualiteService(repository=repo)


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


def get_oauth_service(
    auth_service: AuthService = Depends(get_auth_service),
) -> OAuthService:
    return OAuthService(auth_service=auth_service)


def get_role_request_service(
    repo: IRoleRequestRepository = Depends(get_role_request_repository),
    user_repo: IUserRepository = Depends(get_user_repository),
) -> RoleRequestService:
    return RoleRequestService(repository=repo, user_repository=user_repo)


def get_mobilite_catalog_service(
    repo: IMobiliteCatalogRepository = Depends(get_mobilite_catalog_repository),
    routing: IRoutingGateway = Depends(get_routing_gateway),
    demarche_repo: IDemarcheRepository = Depends(get_demarche_repository),
) -> MobiliteCatalogService:
    return MobiliteCatalogService(
        repository=repo,
        routing_gateway=routing,
        demarche_repository=demarche_repo,
    )


def get_mobilite_transport_service(
    repo: IMobiliteTransportRepository = Depends(get_mobilite_transport_repository),
    routing: IRoutingGateway = Depends(get_routing_gateway),
    user_repo: IUserRepository = Depends(get_user_repository),
    demarche_repo: IDemarcheRepository = Depends(get_demarche_repository),
    tracking_hub: RideTrackingHub = Depends(get_ride_tracking_hub),
) -> MobiliteTransportService:
    return MobiliteTransportService(
        repository=repo,
        routing_gateway=routing,
        user_repository=user_repo,
        demarche_repository=demarche_repo,
        tracking_hub=tracking_hub,
    )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    service: AuthService = Depends(get_auth_service),
) -> UserRead:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise UnauthorizedException("Missing or invalid authentication credentials")
    return await service.get_current_user(credentials.credentials)


async def get_optional_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    service: AuthService = Depends(get_auth_service),
) -> UserRead | None:
    if credentials is None or not credentials.credentials:
        return None
    if credentials.scheme.lower() != "bearer":
        raise UnauthorizedException("Missing or invalid authentication credentials")
    return await service.get_current_user(credentials.credentials)
