from fastapi import APIRouter

from app.api.v1.endpoints import auth, formations, offers, projects
from app.api.v1.endpoints import (
    actualites,
    auth,
    demarches,
    evenements,
    favoris,
    offers,
    projects,
)

api_router = APIRouter()
api_router.include_router(projects.router)
api_router.include_router(auth.router)
api_router.include_router(offers.router)
api_router.include_router(formations.router)
api_router.include_router(favoris.router)
api_router.include_router(demarches.router)
api_router.include_router(evenements.router)
api_router.include_router(actualites.router)
