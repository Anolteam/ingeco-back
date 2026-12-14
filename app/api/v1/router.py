from fastapi import APIRouter

from app.api.v1.endpoints import (
    actualites,
    auth,
    demarches,
    espace_numerique,
    evenements,
    favoris,
    formations,
    mobilite,
    offers,
    projects,
    role_requests,
)

api_router = APIRouter()
api_router.include_router(projects.router)
api_router.include_router(auth.router)
api_router.include_router(offers.router)
api_router.include_router(espace_numerique.router)
api_router.include_router(formations.router)
api_router.include_router(favoris.router)
api_router.include_router(demarches.router)
api_router.include_router(evenements.router)
api_router.include_router(actualites.router)
api_router.include_router(mobilite.router)
api_router.include_router(role_requests.router)
