import asyncio
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import StreamingResponse

from app.api.deps import (
    get_current_user,
    get_mobilite_catalog_service,
    get_mobilite_transport_service,
    get_optional_current_user,
)
from app.core.responses import APIResponse
from app.schemas.mobilite_catalog import (
    DiagnosticMobiliteCreate,
    DiagnosticMobiliteRead,
    DispositifMobiliteCreate,
    DispositifMobiliteFilters,
    DispositifMobiliteRead,
    PointMobiliteCreate,
    PointMobiliteFilters,
    PointMobiliteModerationDecision,
    PointMobiliteProposalCreate,
    PointMobiliteRead,
    StatutValidationPoint,
)
from app.schemas.mobilite_transport import (
    AdresseSuggestionRead,
    BonTransportCreate,
    BonTransportRead,
    ChauffeurMobiliteProfilRead,
    ChauffeurMobiliteProfilUpdate,
    DisponibiliteUpdate,
    ItineraireRead,
    ItineraireRequest,
    PositionChauffeurUpdate,
    StatutTrajet,
    TrajetEvaluationPayload,
    TrajetReservationCreate,
    TrajetReservationRead,
    TrajetSuiviLiveRead,
)
from app.schemas.user import UserRead
from app.services.mobilite_catalog_service import MobiliteCatalogService
from app.services.mobilite_transport_service import MobiliteTransportService

router = APIRouter(prefix="/mobilite", tags=["mobilite"])


@router.get("/points", response_model=APIResponse[list[PointMobiliteRead]])
async def list_points_mobilite(
    filters: Annotated[PointMobiliteFilters, Query()],
    service: MobiliteCatalogService = Depends(get_mobilite_catalog_service),
) -> APIResponse[list[PointMobiliteRead]]:
    """List territorial mobility points (public transit, shared bikes, Navigo, garages)."""
    items = await service.list_points(filters)
    return APIResponse(data=items, message="Mobility points retrieved successfully")


@router.post(
    "/points",
    response_model=APIResponse[PointMobiliteRead],
    status_code=status.HTTP_201_CREATED,
)
async def create_point_mobilite(
    point_in: PointMobiliteCreate,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteCatalogService = Depends(get_mobilite_catalog_service),
) -> APIResponse[PointMobiliteRead]:
    """Publish a new territorial mobility point (partenaire, moderateur, or admin only)."""
    created = await service.create_point(point_in, current_user)
    return APIResponse(data=created, message="Mobility point created successfully")


@router.post(
    "/points/propositions",
    response_model=APIResponse[PointMobiliteRead],
    status_code=status.HTTP_201_CREATED,
)
async def propose_point_mobilite(
    proposal_in: PointMobiliteProposalCreate,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteCatalogService = Depends(get_mobilite_catalog_service),
) -> APIResponse[PointMobiliteRead]:
    """Allow an authenticated user (usager) to propose a territorial POI for moderation."""
    created = await service.propose_point(proposal_in, current_user)
    return APIResponse(
        data=created,
        message="Proposition de point d'intérêt enregistrée pour validation",
    )


@router.get("/points/mes-propositions", response_model=APIResponse[list[PointMobiliteRead]])
async def list_my_proposed_points(
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteCatalogService = Depends(get_mobilite_catalog_service),
) -> APIResponse[list[PointMobiliteRead]]:
    """List points proposed by the authenticated user with their validation status."""
    items = await service.list_my_proposed_points(current_user)
    return APIResponse(data=items, message="User proposed mobility points retrieved successfully")


@router.get("/points/moderation", response_model=APIResponse[list[PointMobiliteRead]])
async def list_points_for_moderation(
    statut: Annotated[StatutValidationPoint | None, Query()] = None,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteCatalogService = Depends(get_mobilite_catalog_service),
) -> APIResponse[list[PointMobiliteRead]]:
    """List territorial points for moderator/admin review."""
    items = await service.list_points_for_moderation(current_user, statut=statut)
    return APIResponse(data=items, message="Moderation queue retrieved successfully")


@router.patch(
    "/points/{point_id}/moderation",
    response_model=APIResponse[PointMobiliteRead],
)
async def moderate_point_mobilite(
    point_id: int,
    decision: PointMobiliteModerationDecision,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteCatalogService = Depends(get_mobilite_catalog_service),
) -> APIResponse[PointMobiliteRead]:
    """Validate or refuse a proposed mobility / POI point (moderateur or admin only)."""
    updated = await service.moderate_point(point_id, decision, current_user)
    return APIResponse(data=updated, message="Mobility point moderation status updated")


@router.delete("/points/{point_id}", response_model=APIResponse[None])
async def delete_point_mobilite(
    point_id: int,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteCatalogService = Depends(get_mobilite_catalog_service),
) -> APIResponse[None]:
    """Delete a mobility point (moderateur or admin only)."""
    await service.delete_point(point_id, current_user)
    return APIResponse(data=None, message="Mobility point deleted successfully")


@router.get("/dispositifs", response_model=APIResponse[list[DispositifMobiliteRead]])
async def list_dispositifs_mobilite(
    filters: Annotated[DispositifMobiliteFilters, Query()],
    service: MobiliteCatalogService = Depends(get_mobilite_catalog_service),
) -> APIResponse[list[DispositifMobiliteRead]]:
    """List solidarity mobility devices (Navigo, microcredit, garages, driving aids)."""
    items = await service.list_dispositifs(filters)
    return APIResponse(data=items, message="Mobility devices retrieved successfully")


@router.post(
    "/dispositifs",
    response_model=APIResponse[DispositifMobiliteRead],
    status_code=status.HTTP_201_CREATED,
)
async def create_dispositif_mobilite(
    dispositif_in: DispositifMobiliteCreate,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteCatalogService = Depends(get_mobilite_catalog_service),
) -> APIResponse[DispositifMobiliteRead]:
    """Publish a new solidarity mobility device (partenaire or admin only)."""
    created = await service.create_dispositif(dispositif_in, current_user)
    return APIResponse(data=created, message="Mobility device created successfully")


@router.post(
    "/diagnostics",
    response_model=APIResponse[DiagnosticMobiliteRead],
    status_code=status.HTTP_201_CREATED,
)
async def evaluer_diagnostic_mobilite(
    diag_in: DiagnosticMobiliteCreate,
    current_user: UserRead | None = Depends(get_optional_current_user),
    service: MobiliteCatalogService = Depends(get_mobilite_catalog_service),
) -> APIResponse[DiagnosticMobiliteRead]:
    """Evaluate a personalized mobility diagnostic to reach an outlying training site."""
    result = await service.evaluer_diagnostic(diag_in, current_user)
    return APIResponse(data=result, message="Mobility diagnostic evaluated successfully")


@router.get("/diagnostics/me", response_model=APIResponse[list[DiagnosticMobiliteRead]])
async def list_mes_diagnostics_mobilite(
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteCatalogService = Depends(get_mobilite_catalog_service),
) -> APIResponse[list[DiagnosticMobiliteRead]]:
    """List personalized mobility diagnostics saved by the authenticated user."""
    items = await service.list_mes_diagnostics(current_user)
    return APIResponse(data=items, message="Diagnostics retrieved successfully")


@router.get("/adresses", response_model=APIResponse[list[AdresseSuggestionRead]])
async def suggerer_adresses_mobilite(
    q: Annotated[str, Query(max_length=150)] = "",
    limit: Annotated[int, Query(ge=1, le=20)] = 8,
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[list[AdresseSuggestionRead]]:
    """Suggest verified addresses in Seine-Saint-Denis and Île-de-France for ride booking."""
    items = await service.suggerer_adresses(q, limit=limit)
    return APIResponse(data=items, message="Address suggestions retrieved successfully")


@router.get("/adresses/reverse", response_model=APIResponse[AdresseSuggestionRead])
async def reverse_geocode_adresse(
    lat: Annotated[float, Query(ge=-90.0, le=90.0)],
    lon: Annotated[float, Query(ge=-180.0, le=180.0)],
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[AdresseSuggestionRead]:
    """Resolve user GPS coordinates into a default departure address."""
    address = await service.reverse_geocode_position(lat, lon)
    return APIResponse(data=address, message="Coordinates reverse-geocoded successfully")


@router.post("/itineraire", response_model=APIResponse[ItineraireRead])
async def calculer_itineraire(
    payload: ItineraireRequest,
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[ItineraireRead]:
    """Calculate the road itinerary, duration, polyline geometry, and solidarity fare."""
    route = await service.calculer_itineraire(payload)
    return APIResponse(data=route, message="Itinerary calculated successfully")


@router.get("/bons/me", response_model=APIResponse[list[BonTransportRead]])
async def list_mes_bons_transport(
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[list[BonTransportRead]]:
    """List solidarity transport vouchers owned by the authenticated user."""
    items = await service.list_mes_bons(current_user)
    return APIResponse(data=items, message="Transport vouchers retrieved successfully")


@router.post(
    "/bons",
    response_model=APIResponse[BonTransportRead],
    status_code=status.HTTP_201_CREATED,
)
async def creer_bon_transport(
    bon_in: BonTransportCreate,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[BonTransportRead]:
    """Allocate a solidarity transport voucher to an usager (partenaire or admin only)."""
    created = await service.creer_bon_transport(bon_in, current_user)
    return APIResponse(data=created, message="Transport voucher created successfully")


@router.post(
    "/trajets",
    response_model=APIResponse[TrajetReservationRead],
    status_code=status.HTTP_201_CREATED,
)
async def creer_trajet(
    trajet_in: TrajetReservationCreate,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[TrajetReservationRead]:
    """Book a solidarity ride with route calculation and optional voucher deduction."""
    created = await service.creer_trajet(trajet_in, current_user)
    return APIResponse(data=created, message="Ride reservation created successfully")


@router.get("/trajets/me", response_model=APIResponse[list[TrajetReservationRead]])
async def list_mes_trajets(
    date_depart: Annotated[date | None, Query()] = None,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[list[TrajetReservationRead]]:
    """List the authenticated user's ride reservations, live status, and calculated routes."""
    items = await service.list_mes_trajets(current_user, date_depart=date_depart)
    return APIResponse(data=items, message="Rides retrieved successfully")


@router.get("/trajets/{id_trajet}/itineraire", response_model=APIResponse[ItineraireRead])
async def get_trajet_itineraire(
    id_trajet: int,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[ItineraireRead]:
    """Resolve and cache the real road itinerary for an existing ride reservation."""
    route = await service.resolve_trajet_itineraire(id_trajet, current_user)
    return APIResponse(data=route, message="Ride itinerary resolved successfully")


@router.get("/trajets/{id_trajet}/suivi", response_model=APIResponse[TrajetSuiviLiveRead])
async def get_trajet_suivi_live(
    id_trajet: int,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[TrajetSuiviLiveRead]:
    """Return the latest live tracking snapshot for an authorized ride participant."""
    snapshot = await service.get_trajet_suivi_live(id_trajet, current_user)
    return APIResponse(data=snapshot, message="Live ride tracking snapshot retrieved successfully")


@router.post("/trajets/{id_trajet}/position", response_model=APIResponse[TrajetSuiviLiveRead])
async def update_trajet_position(
    id_trajet: int,
    payload: PositionChauffeurUpdate,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[TrajetSuiviLiveRead]:
    """Push the driver's real-time GPS position and notify connected ride followers."""
    snapshot = await service.update_trajet_position(id_trajet, payload, current_user)
    return APIResponse(data=snapshot, message="Driver live position updated successfully")


@router.get("/trajets/{id_trajet}/suivi/stream")
async def stream_trajet_suivi_live(
    id_trajet: int,
    request: Request,
    max_events: Annotated[int | None, Query(ge=1, le=100)] = None,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> StreamingResponse:
    """Stream real-time Server-Sent Events updates for a solidarity ride."""
    initial = await service.get_trajet_suivi_live(id_trajet, current_user)
    terminal_statuses = {StatutTrajet.TERMINEE, StatutTrajet.ANNULEE}

    async def event_generator():
        yield f"event: position\ndata: {initial.model_dump_json()}\n\n"
        if initial.statut_trajet in terminal_statuses or max_events == 1:
            return

        sent = 1
        queue = service.subscribe_trajet_live(id_trajet)
        try:
            while max_events is None or sent < max_events:
                if await request.is_disconnected():
                    break
                try:
                    snapshot = await asyncio.wait_for(queue.get(), timeout=15.0)
                except TimeoutError:
                    yield ": heartbeat\n\n"
                    continue
                yield f"event: position\ndata: {snapshot.model_dump_json()}\n\n"
                sent += 1
                if snapshot.statut_trajet in terminal_statuses:
                    break
        finally:
            service.unsubscribe_trajet_live(id_trajet, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/trajets/{id_trajet}/annuler", response_model=APIResponse[TrajetReservationRead])
async def annuler_trajet(
    id_trajet: int,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[TrajetReservationRead]:
    """Cancel a pending or confirmed ride reservation and restore any applied voucher."""
    updated = await service.annuler_trajet(id_trajet, current_user)
    return APIResponse(data=updated, message="Ride cancelled successfully")


@router.post("/trajets/{id_trajet}/evaluer", response_model=APIResponse[TrajetReservationRead])
async def evaluer_trajet(
    id_trajet: int,
    payload: TrajetEvaluationPayload,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[TrajetReservationRead]:
    """Rate a completed solidarity ride (1 to 5)."""
    updated = await service.evaluer_trajet(id_trajet, payload, current_user)
    return APIResponse(data=updated, message="Ride evaluated successfully")


@router.get("/chauffeur/profil", response_model=APIResponse[ChauffeurMobiliteProfilRead | None])
async def get_chauffeur_profil(
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[ChauffeurMobiliteProfilRead | None]:
    """Retrieve the authenticated driver's operational profile and vehicle."""
    profil = await service.get_chauffeur_profil(current_user)
    return APIResponse(data=profil, message="Driver profile retrieved successfully")


@router.put("/chauffeur/profil", response_model=APIResponse[ChauffeurMobiliteProfilRead])
async def update_chauffeur_profil(
    payload: ChauffeurMobiliteProfilUpdate,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[ChauffeurMobiliteProfilRead]:
    """Create or update the authenticated driver's operational profile and vehicle."""
    profil = await service.update_chauffeur_profil(payload, current_user)
    return APIResponse(data=profil, message="Driver profile updated successfully")


@router.patch(
    "/chauffeur/disponibilite",
    response_model=APIResponse[ChauffeurMobiliteProfilRead],
)
async def update_chauffeur_disponibilite(
    payload: DisponibiliteUpdate,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[ChauffeurMobiliteProfilRead]:
    """Toggle driver service availability (disponible / hors_service)."""
    profil = await service.set_disponibilite(payload.statut_activite, current_user)
    return APIResponse(data=profil, message="Driver availability updated successfully")


@router.get("/chauffeur/courses", response_model=APIResponse[list[TrajetReservationRead]])
async def list_courses_chauffeur(
    date_depart: Annotated[date | None, Query()] = None,
    statut: Annotated[StatutTrajet | None, Query()] = None,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[list[TrajetReservationRead]]:
    """List incoming ride requests and rides assigned to the authenticated driver."""
    items = await service.list_courses_chauffeur(
        current_user,
        date_depart=date_depart,
        statut=statut,
    )
    return APIResponse(data=items, message="Driver courses retrieved successfully")


@router.get("/admin/trajets", response_model=APIResponse[list[TrajetReservationRead]])
async def list_admin_trajets(
    date_depart: Annotated[date | None, Query()] = None,
    statut: Annotated[StatutTrajet | None, Query()] = None,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[list[TrajetReservationRead]]:
    """List all solidarity rides across the platform (admin only)."""
    items = await service.list_tous_trajets_admin(
        current_user,
        date_depart=date_depart,
        statut=statut,
    )
    return APIResponse(data=items, message="All platform rides retrieved successfully")


@router.post(
    "/chauffeur/courses/{id_trajet}/accepter",
    response_model=APIResponse[TrajetReservationRead],
)
async def accepter_course(
    id_trajet: int,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[TrajetReservationRead]:
    """Accept an incoming solidarity ride request."""
    updated = await service.accepter_course(id_trajet, current_user)
    return APIResponse(data=updated, message="Course accepted successfully")


@router.post(
    "/chauffeur/courses/{id_trajet}/refuser",
    response_model=APIResponse[None],
)
async def refuser_course(
    id_trajet: int,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[None]:
    """Decline a pending ride request for the current driver."""
    await service.refuser_course(id_trajet, current_user)
    return APIResponse(data=None, message="Course declined successfully")


@router.post(
    "/chauffeur/courses/{id_trajet}/demarrer",
    response_model=APIResponse[TrajetReservationRead],
)
async def demarrer_course(
    id_trajet: int,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[TrajetReservationRead]:
    """Start an accepted ride (transitions to en_cours)."""
    updated = await service.demarrer_course(id_trajet, current_user)
    return APIResponse(data=updated, message="Course started successfully")


@router.post(
    "/chauffeur/courses/{id_trajet}/terminer",
    response_model=APIResponse[TrajetReservationRead],
)
async def terminer_course(
    id_trajet: int,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[TrajetReservationRead]:
    """Complete an in-progress ride (transitions to terminee)."""
    updated = await service.terminer_course(id_trajet, current_user)
    return APIResponse(data=updated, message="Course completed successfully")


@router.delete(
    "/chauffeur/courses/{id_trajet}/position",
    response_model=APIResponse[TrajetSuiviLiveRead],
)
async def clear_course_position(
    id_trajet: int,
    current_user: UserRead = Depends(get_current_user),
    service: MobiliteTransportService = Depends(get_mobilite_transport_service),
) -> APIResponse[TrajetSuiviLiveRead]:
    """Immediately clear live driver GPS coordinates from memory (RGPD withdrawal)."""
    snapshot = await service.clear_trajet_position(id_trajet, current_user)
    return APIResponse(data=snapshot, message="Driver live GPS position purged")
