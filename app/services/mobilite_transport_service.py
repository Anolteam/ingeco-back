import asyncio
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from app.core.exceptions import (
    ConflictException,
    ForbiddenException,
    NotFoundException,
    ValidationException,
)
from app.repositories.demarche_repository import IDemarcheRepository
from app.repositories.mobilite_transport_repository import IMobiliteTransportRepository
from app.repositories.routing_gateway import IRoutingGateway, haversine_km
from app.repositories.user_repository import IUserRepository
from app.schemas.demarche import DemarcheCreate, StatutDemarche, TypeDemarche
from app.schemas.mobilite_transport import (
    AdresseSuggestionRead,
    BonTransportCreate,
    BonTransportRead,
    ChauffeurMobiliteProfilRead,
    ChauffeurMobiliteProfilUpdate,
    ItineraireRead,
    ItineraireRequest,
    PositionChauffeurUpdate,
    StatutActiviteChauffeur,
    StatutBonTransport,
    StatutTrajet,
    TrajetCreateData,
    TrajetEvaluationPayload,
    TrajetReservationCreate,
    TrajetReservationRead,
    TrajetSuiviLiveRead,
    TrajetUpdateData,
    VehiculePayload,
)
from app.schemas.user import ChauffeurProfile, TypeProfil, UserRead, UserUpdate
from app.services.ride_tracking_hub import RideTrackingHub

_VOUCHER_ISSUERS = frozenset({TypeProfil.ADMIN, TypeProfil.PARTENAIRE})
_CHAUFFEUR_ROLES = frozenset({TypeProfil.CHAUFFEUR, TypeProfil.ADMIN})


class MobiliteTransportService:
    """Use cases for route calculation, solidarity vouchers, bookings, and driver workflow."""

    def __init__(
        self,
        repository: IMobiliteTransportRepository,
        routing_gateway: IRoutingGateway,
        user_repository: IUserRepository | None = None,
        demarche_repository: IDemarcheRepository | None = None,
        tracking_hub: RideTrackingHub | None = None,
    ) -> None:
        self._repo = repository
        self._routing = routing_gateway
        self._users = user_repository
        self._demarches = demarche_repository
        self._tracking_hub = tracking_hub or RideTrackingHub()
        self._trajet_demarche_ids: dict[int, int] = {}

    async def calculer_itineraire(self, payload: ItineraireRequest) -> ItineraireRead:
        return await self._routing.compute_route(payload.adresse_depart, payload.adresse_arrivee)

    async def suggerer_adresses(
        self, query: str = "", limit: int = 8
    ) -> list[AdresseSuggestionRead]:
        """Return verified addresses in Seine-Saint-Denis / Île-de-France for autocomplete."""
        return await self._routing.suggest_addresses(query, limit=limit)

    async def reverse_geocode_position(
        self, latitude: float, longitude: float
    ) -> AdresseSuggestionRead:
        """Resolve GPS coordinates to a readable territorial address."""
        return await self._routing.reverse_geocode(latitude, longitude)

    async def list_mes_bons(self, current_user: UserRead) -> list[BonTransportRead]:
        bons = await self._repo.list_bons_by_usager(current_user.id_utilisateur)
        if not bons:
            welcome = await self._repo.create_bon(
                BonTransportCreate(
                    id_usager=current_user.id_utilisateur,
                    montant_charge=Decimal("8.00"),
                    date_expiration=date.today() + timedelta(days=90),
                    nom_structure="INGECO Territoires 93 (Bon Solidarité)",
                ),
                code_bon=f"BON-93-{current_user.id_utilisateur:03d}-8E",
            )
            return [welcome]
        return bons

    async def creer_bon_transport(
        self, bon_in: BonTransportCreate, current_user: UserRead
    ) -> BonTransportRead:
        if current_user.type_profil not in _VOUCHER_ISSUERS:
            raise ForbiddenException(
                "Seuls les partenaires et administrateurs peuvent attribuer un bon transport."
            )
        if bon_in.date_expiration < date.today():
            raise ValidationException("La date d'expiration du bon doit être future.")
        code_bon = f"BON-93-{uuid.uuid4().hex[:6].upper()}"
        return await self._repo.create_bon(bon_in, code_bon=code_bon)

    async def _apply_voucher(
        self,
        code_bon: str | None,
        tarif_total: Decimal,
        user_id: int,
    ) -> tuple[int | None, str | None, Decimal, Decimal]:
        if code_bon is None:
            return None, None, Decimal("0.00"), tarif_total

        bon = await self._repo.get_bon_by_code(code_bon)
        if bon is None:
            raise NotFoundException(f"Bon transport '{code_bon}' introuvable.")
        if bon.id_usager != user_id:
            raise ForbiddenException("Ce bon transport appartient à un autre usager.")
        if bon.statut != StatutBonTransport.ACTIF or bon.date_expiration < date.today():
            raise ConflictException("Ce bon transport n'est plus actif ou est expiré.")

        montant_applique = min(bon.montant_charge, tarif_total).quantize(Decimal("0.01"))
        reste = max(tarif_total - montant_applique, Decimal("0.00")).quantize(Decimal("0.01"))
        await self._repo.update_bon_statut(bon.id_bon, StatutBonTransport.UTILISE)
        return bon.id_bon, bon.code_bon, montant_applique, reste

    async def creer_trajet(
        self,
        trajet_in: TrajetReservationCreate,
        current_user: UserRead,
    ) -> TrajetReservationRead:
        if trajet_in.date_heure_depart <= datetime.now() - timedelta(minutes=1):
            raise ValidationException("La date et l'heure de départ doivent être dans le futur.")

        itineraire = await self._routing.compute_route(
            trajet_in.adresse_depart, trajet_in.adresse_arrivee
        )
        tarif_total = itineraire.tarif_solidaire_estime
        id_bon, code_bon, montant_bon, reste = await self._apply_voucher(
            trajet_in.code_bon, tarif_total, current_user.id_utilisateur
        )

        notif = (
            f"SMS / In-App : Réservation enregistrée ({itineraire.distance_km:.1f} km, "
            f"~{itineraire.duree_minutes} min). En attente d'un chauffeur solidaire."
        )
        created = await self._repo.create_trajet(
            TrajetCreateData(
                usager_id=current_user.id_utilisateur,
                trajet_in=trajet_in,
                itineraire=itineraire,
                tarif_total=tarif_total,
                reste_a_charger_usager=reste,
                nom_usager=f"{current_user.prenom} {current_user.nom}",
                id_bon=id_bon,
                code_bon_applique=code_bon,
                montant_bon_applique=montant_bon,
                notifications=[notif],
            )
        )

        if self._demarches is not None:
            demarche = await self._demarches.create(
                current_user.id_utilisateur,
                DemarcheCreate(
                    type_demarche=TypeDemarche.RESERVATION_TRANSPORT,
                    reference_id=created.id_trajet,
                ),
            )
            self._trajet_demarche_ids[created.id_trajet] = demarche.id_demarche

        return created

    async def list_mes_trajets(
        self,
        current_user: UserRead,
        *,
        date_depart: date | None = None,
    ) -> list[TrajetReservationRead]:
        return await self._repo.list_trajets_by_usager(
            current_user.id_utilisateur,
            date_depart=date_depart,
        )

    async def _get_trajet_or_404(self, trajet_id: int) -> TrajetReservationRead:
        trajet = await self._repo.get_trajet_by_id(trajet_id)
        if trajet is None:
            raise NotFoundException(f"Trajet '{trajet_id}' introuvable.")
        return trajet

    async def resolve_trajet_itineraire(
        self,
        trajet_id: int,
        current_user: UserRead,
    ) -> ItineraireRead:
        """Return or upgrade a ride's route to a real OSRM road itinerary."""
        trajet = await self._get_trajet_or_404(trajet_id)
        if (
            trajet.id_usager != current_user.id_utilisateur
            and current_user.type_profil not in _CHAUFFEUR_ROLES
        ):
            raise ForbiddenException("Accès non autorisé à l'itinéraire de cette course.")
        if trajet.itineraire.source_calcul == "osrm" and len(trajet.itineraire.geometrie) > 6:
            return trajet.itineraire
        computed = await self._routing.compute_route(trajet.adresse_depart, trajet.adresse_arrivee)
        await self._repo.update_trajet(trajet_id, TrajetUpdateData(itineraire=computed))
        return computed

    async def _sync_demarche(self, trajet_id: int, statut: StatutDemarche) -> None:
        demarche_id = self._trajet_demarche_ids.get(trajet_id)
        if self._demarches is not None and demarche_id is not None:
            await self._demarches.update_status(demarche_id, statut)

    async def annuler_trajet(self, trajet_id: int, current_user: UserRead) -> TrajetReservationRead:
        trajet = await self._get_trajet_or_404(trajet_id)
        if (
            trajet.id_usager != current_user.id_utilisateur
            and current_user.type_profil != TypeProfil.ADMIN
        ):
            raise ForbiddenException("Vous ne pouvez annuler que vos propres réservations.")
        if trajet.statut_trajet not in (StatutTrajet.EN_ATTENTE, StatutTrajet.CONFIRMEE):
            raise ConflictException(
                "Impossible d'annuler un trajet déjà démarré, terminé ou annulé."
            )
        if trajet.id_bon is not None:
            await self._repo.update_bon_statut(trajet.id_bon, StatutBonTransport.ACTIF)

        updated = await self._repo.update_trajet(
            trajet_id,
            TrajetUpdateData(
                statut_trajet=StatutTrajet.ANNULEE,
                notification=(
                    "SMS / In-App : Réservation annulée. Votre bon éventuel a été recrédité."
                ),
            ),
        )
        await self._sync_demarche(trajet_id, StatutDemarche.REJETEE)
        if updated is None:  # pragma: no cover - defensive guard
            raise NotFoundException(f"Trajet '{trajet_id}' introuvable.")
        self._tracking_hub.clear_position(trajet_id)
        self._tracking_hub.publish(self._build_live_snapshot(updated))
        return updated

    async def evaluer_trajet(
        self,
        trajet_id: int,
        payload: TrajetEvaluationPayload,
        current_user: UserRead,
    ) -> TrajetReservationRead:
        trajet = await self._get_trajet_or_404(trajet_id)
        if trajet.id_usager != current_user.id_utilisateur:
            raise ForbiddenException("Vous ne pouvez évaluer que vos propres trajets.")
        if trajet.statut_trajet != StatutTrajet.TERMINEE:
            raise ConflictException("Le trajet doit être terminé avant d'être évalué.")
        updated = await self._repo.update_trajet(
            trajet_id,
            TrajetUpdateData(
                note_evaluation=payload.note_evaluation,
                notification=f"Merci pour votre note ({payload.note_evaluation}/5) !",
            ),
        )
        if updated is None:  # pragma: no cover - defensive guard
            raise NotFoundException(f"Trajet '{trajet_id}' introuvable.")
        return updated

    @staticmethod
    def _ensure_chauffeur(current_user: UserRead) -> None:
        if current_user.type_profil not in _CHAUFFEUR_ROLES:
            raise ForbiddenException("Espace réservé aux chauffeurs solidaires.")

    async def _sync_chauffeur_user_profile(
        self,
        profil: ChauffeurMobiliteProfilRead,
        current_user: UserRead,
    ) -> None:
        if self._users is not None and current_user.type_profil == TypeProfil.CHAUFFEUR:
            await self._users.update(
                current_user.id_utilisateur,
                UserUpdate(
                    chauffeur_profile=ChauffeurProfile(
                        num_permis=profil.num_permis,
                        num_carte_vtc=profil.num_carte_vtc,
                        en_insertion=profil.en_insertion,
                        statut_activite=profil.statut_activite.value,
                    )
                ),
            )

    async def _ensure_default_chauffeur_profil(
        self, current_user: UserRead
    ) -> ChauffeurMobiliteProfilRead:
        profil = await self._repo.get_chauffeur_profil(current_user.id_utilisateur)
        if profil is not None:
            return profil
        default_payload = ChauffeurMobiliteProfilUpdate(
            num_permis=f"PERM-93-{current_user.id_utilisateur:04d}",
            num_carte_vtc=None,
            en_insertion=True,
            zone_intervention="Seine-Saint-Denis (93)",
            vehicule=VehiculePayload(
                immatriculation=f"SOL-{current_user.id_utilisateur:03d}-93",
                marque="Véhicule",
                modele="Solidaire INGECO",
                capacite=4,
                adapte_pmr=True,
            ),
        )
        created = await self._repo.upsert_chauffeur_profil(
            current_user.id_utilisateur,
            default_payload,
        )
        await self._sync_chauffeur_user_profile(created, current_user)
        return created

    async def get_chauffeur_profil(
        self, current_user: UserRead
    ) -> ChauffeurMobiliteProfilRead | None:
        self._ensure_chauffeur(current_user)
        return await self._ensure_default_chauffeur_profil(current_user)

    async def update_chauffeur_profil(
        self,
        payload: ChauffeurMobiliteProfilUpdate,
        current_user: UserRead,
    ) -> ChauffeurMobiliteProfilRead:
        self._ensure_chauffeur(current_user)
        profil = await self._repo.upsert_chauffeur_profil(
            current_user.id_utilisateur,
            payload,
        )
        await self._sync_chauffeur_user_profile(profil, current_user)
        return profil

    async def set_disponibilite(
        self,
        statut_activite: StatutActiviteChauffeur,
        current_user: UserRead,
    ) -> ChauffeurMobiliteProfilRead:
        self._ensure_chauffeur(current_user)
        await self._ensure_default_chauffeur_profil(current_user)
        updated = await self._repo.update_chauffeur_statut(
            current_user.id_utilisateur, statut_activite
        )
        if updated is None:  # pragma: no cover - defensive guard
            raise ConflictException("Impossible de mettre à jour votre disponibilité chauffeur.")
        await self._sync_chauffeur_user_profile(updated, current_user)
        return updated

    async def list_courses_chauffeur(
        self,
        current_user: UserRead,
        *,
        date_depart: date | None = None,
        statut: StatutTrajet | None = None,
    ) -> list[TrajetReservationRead]:
        self._ensure_chauffeur(current_user)
        return await self._repo.list_courses_for_chauffeur(
            current_user.id_utilisateur,
            date_depart=date_depart,
            statut=statut,
        )

    async def list_tous_trajets_admin(
        self,
        current_user: UserRead,
        *,
        date_depart: date | None = None,
        statut: StatutTrajet | None = None,
    ) -> list[TrajetReservationRead]:
        if current_user.type_profil != TypeProfil.ADMIN:
            raise ForbiddenException("Supervision réservée aux administrateurs.")
        return await self._repo.list_all_trajets(
            date_depart=date_depart,
            statut=statut,
        )

    async def accepter_course(
        self, trajet_id: int, current_user: UserRead
    ) -> TrajetReservationRead:
        self._ensure_chauffeur(current_user)
        profil = await self._ensure_default_chauffeur_profil(current_user)
        if profil.statut_activite != StatutActiviteChauffeur.DISPONIBLE:
            raise ConflictException(
                "Vous êtes actuellement hors service. "
                "Activez votre disponibilité pour accepter une course."
            )
        trajet = await self._get_trajet_or_404(trajet_id)
        if trajet.statut_trajet != StatutTrajet.EN_ATTENTE or trajet.id_chauffeur is not None:
            raise ConflictException("Cette course n'est plus disponible.")

        vehicule_resume = (
            f"{profil.vehicule.marque} {profil.vehicule.modele} ({profil.vehicule.immatriculation})"
            if profil.vehicule is not None
            else "Véhicule solidaire"
        )
        nom_chauffeur = f"{current_user.prenom} {current_user.nom}"
        updated = await self._repo.update_trajet(
            trajet_id,
            TrajetUpdateData(
                statut_trajet=StatutTrajet.CONFIRMEE,
                id_chauffeur=current_user.id_utilisateur,
                nom_chauffeur=nom_chauffeur,
                vehicule_resume=vehicule_resume,
                notification=(
                    f"SMS / In-App : Course confirmée par {nom_chauffeur} ({vehicule_resume}). "
                    "L'itinéraire calculé est disponible sur la carte."
                ),
            ),
        )
        await self._sync_demarche(trajet_id, StatutDemarche.VALIDEE)
        if updated is None:  # pragma: no cover - defensive guard
            raise NotFoundException(f"Trajet '{trajet_id}' introuvable.")
        self._tracking_hub.publish(self._build_live_snapshot(updated))
        return updated

    async def refuser_course(self, trajet_id: int, current_user: UserRead) -> None:
        self._ensure_chauffeur(current_user)
        trajet = await self._get_trajet_or_404(trajet_id)
        if trajet.statut_trajet != StatutTrajet.EN_ATTENTE:
            raise ConflictException("Seule une course en attente peut être refusée.")
        await self._repo.mark_trajet_refused(trajet_id, current_user.id_utilisateur)

    async def demarrer_course(
        self, trajet_id: int, current_user: UserRead
    ) -> TrajetReservationRead:
        self._ensure_chauffeur(current_user)
        trajet = await self._get_trajet_or_404(trajet_id)
        if trajet.id_chauffeur != current_user.id_utilisateur:
            raise ForbiddenException("Cette course est assignée à un autre chauffeur.")
        if trajet.statut_trajet != StatutTrajet.CONFIRMEE:
            raise ConflictException("La course doit être confirmée avant d'être démarrée.")
        updated = await self._repo.update_trajet(
            trajet_id,
            TrajetUpdateData(
                statut_trajet=StatutTrajet.EN_COURS,
                notification="SMS / In-App : Votre chauffeur est en route vers votre destination.",
            ),
        )
        await self._sync_demarche(trajet_id, StatutDemarche.EN_COURS)
        if updated is None:  # pragma: no cover - defensive guard
            raise NotFoundException(f"Trajet '{trajet_id}' introuvable.")
        self._tracking_hub.publish(self._build_live_snapshot(updated))
        return updated

    async def terminer_course(
        self, trajet_id: int, current_user: UserRead
    ) -> TrajetReservationRead:
        self._ensure_chauffeur(current_user)
        trajet = await self._get_trajet_or_404(trajet_id)
        if trajet.id_chauffeur != current_user.id_utilisateur:
            raise ForbiddenException("Cette course est assignée à un autre chauffeur.")
        if trajet.statut_trajet != StatutTrajet.EN_COURS:
            raise ConflictException("La course doit être en cours pour être terminée.")
        updated = await self._repo.update_trajet(
            trajet_id,
            TrajetUpdateData(
                statut_trajet=StatutTrajet.TERMINEE,
                notification="SMS / In-App : Trajet terminé ! Vous pouvez évaluer votre course.",
            ),
        )
        await self._sync_demarche(trajet_id, StatutDemarche.TERMINEE)
        if updated is None:  # pragma: no cover - defensive guard
            raise NotFoundException(f"Trajet '{trajet_id}' introuvable.")
        self._tracking_hub.clear_position(trajet_id)
        self._tracking_hub.publish(self._build_live_snapshot(updated))
        return updated

    @staticmethod
    def _assert_can_view_trajet_live(
        trajet: TrajetReservationRead,
        current_user: UserRead,
    ) -> None:
        if (
            trajet.id_usager == current_user.id_utilisateur
            or trajet.id_chauffeur == current_user.id_utilisateur
            or current_user.type_profil == TypeProfil.ADMIN
        ):
            return
        raise ForbiddenException("Accès non autorisé au suivi en direct de cette course.")

    def _build_live_snapshot(self, trajet: TrajetReservationRead) -> TrajetSuiviLiveRead:
        route = trajet.itineraire
        live_pos = self._tracking_hub.get_position(trajet.id_trajet)

        if (
            live_pos is not None
            and trajet.statut_trajet in (StatutTrajet.CONFIRMEE, StatutTrajet.EN_COURS)
        ):
            target_lat, target_lon = (
                (route.depart_lat, route.depart_lon)
                if trajet.statut_trajet == StatutTrajet.CONFIRMEE
                else (route.arrivee_lat, route.arrivee_lon)
            )
            crow_km = haversine_km(
                live_pos.latitude, live_pos.longitude, target_lat, target_lon
            )
            remaining_km = round(max(crow_km * 1.2, 0.0), 2)
            effective_speed = min(max(live_pos.speed_kmh or 24.0, 15.0), 70.0)
            eta_minutes = (
                0
                if remaining_km < 0.08
                else max(int(round((remaining_km / effective_speed) * 60)), 1)
            )
            if trajet.statut_trajet == StatutTrajet.CONFIRMEE:
                progress = 20 if remaining_km < 0.3 else 15
            else:
                total_km = max(float(route.distance_km), 0.2)
                progress = min(99, max(5, int(round((1.0 - remaining_km / total_km) * 100))))

            return TrajetSuiviLiveRead(
                id_trajet=trajet.id_trajet,
                statut_trajet=trajet.statut_trajet,
                latitude=live_pos.latitude,
                longitude=live_pos.longitude,
                heading=live_pos.heading,
                speed_kmh=live_pos.speed_kmh,
                distance_restante_km=remaining_km,
                eta_minutes=eta_minutes,
                progression_pct=progress,
                source_position="gps_chauffeur",
                updated_at=live_pos.updated_at,
                nom_chauffeur=trajet.nom_chauffeur,
                vehicule_resume=trajet.vehicule_resume,
            )

        now = datetime.now(UTC)
        pts = route.geometrie
        mid_pt = pts[len(pts) // 2] if pts else (route.depart_lat, route.depart_lon)
        if trajet.statut_trajet == StatutTrajet.TERMINEE:
            lat, lon = route.arrivee_lat, route.arrivee_lon
            rem_km, eta_min, pct = 0.0, 0, 100
        elif trajet.statut_trajet == StatutTrajet.EN_COURS:
            lat, lon = mid_pt
            rem_km = round(float(route.distance_km) * 0.5, 2)
            eta_min = max(int(round(route.duree_minutes * 0.5)), 1)
            pct = 50
        elif trajet.statut_trajet == StatutTrajet.CONFIRMEE:
            lat, lon = route.depart_lat, route.depart_lon
            rem_km = round(float(route.distance_km), 2)
            eta_min = int(route.duree_minutes)
            pct = 10
        elif trajet.statut_trajet == StatutTrajet.ANNULEE:
            lat, lon = route.depart_lat, route.depart_lon
            rem_km, eta_min, pct = 0.0, 0, 0
        else:
            lat, lon = route.depart_lat, route.depart_lon
            rem_km = round(float(route.distance_km), 2)
            eta_min = int(route.duree_minutes)
            pct = 0

        return TrajetSuiviLiveRead(
            id_trajet=trajet.id_trajet,
            statut_trajet=trajet.statut_trajet,
            latitude=lat,
            longitude=lon,
            distance_restante_km=rem_km,
            eta_minutes=eta_min,
            progression_pct=pct,
            source_position="estimation",
            updated_at=now,
            nom_chauffeur=trajet.nom_chauffeur,
            vehicule_resume=trajet.vehicule_resume,
        )

    async def get_trajet_suivi_live(
        self, trajet_id: int, current_user: UserRead
    ) -> TrajetSuiviLiveRead:
        """Return the latest live tracking snapshot for an authorized participant."""
        trajet = await self._get_trajet_or_404(trajet_id)
        self._assert_can_view_trajet_live(trajet, current_user)
        return self._build_live_snapshot(trajet)

    async def update_trajet_position(
        self,
        trajet_id: int,
        payload: PositionChauffeurUpdate,
        current_user: UserRead,
    ) -> TrajetSuiviLiveRead:
        """Push a new driver GPS coordinate and broadcast the live snapshot."""
        self._ensure_chauffeur(current_user)
        trajet = await self._get_trajet_or_404(trajet_id)
        if (
            trajet.id_chauffeur != current_user.id_utilisateur
            and current_user.type_profil != TypeProfil.ADMIN
        ):
            raise ForbiddenException("Cette course est assignée à un autre chauffeur.")
        if trajet.statut_trajet not in (StatutTrajet.CONFIRMEE, StatutTrajet.EN_COURS):
            raise ConflictException(
                "Le partage de position n'est actif que sur une course confirmée ou en cours."
            )
        self._tracking_hub.set_position(
            trajet_id,
            latitude=payload.latitude,
            longitude=payload.longitude,
            heading=payload.heading,
            speed_kmh=payload.speed_kmh,
        )
        snapshot = self._build_live_snapshot(trajet)
        self._tracking_hub.publish(snapshot)
        return snapshot

    async def clear_trajet_position(
        self,
        trajet_id: int,
        current_user: UserRead,
    ) -> TrajetSuiviLiveRead:
        """Immediately purge live driver GPS coordinates from RAM (RGPD consent withdrawal)."""
        self._ensure_chauffeur(current_user)
        trajet = await self._get_trajet_or_404(trajet_id)
        if (
            trajet.id_chauffeur != current_user.id_utilisateur
            and current_user.type_profil != TypeProfil.ADMIN
        ):
            raise ForbiddenException("Cette course est assignée à un autre chauffeur.")
        self._tracking_hub.clear_position(trajet_id)
        snapshot = self._build_live_snapshot(trajet)
        self._tracking_hub.publish(snapshot)
        return snapshot

    def subscribe_trajet_live(self, trajet_id: int) -> asyncio.Queue[TrajetSuiviLiveRead]:
        return self._tracking_hub.subscribe(trajet_id)

    def unsubscribe_trajet_live(
        self,
        trajet_id: int,
        queue: asyncio.Queue[TrajetSuiviLiveRead],
    ) -> None:
        self._tracking_hub.unsubscribe(trajet_id, queue)
