from datetime import datetime, time, timedelta

from pydantic import ValidationError

from app.core.exceptions import (
    ConflictException,
    ForbiddenException,
    NotFoundException,
    ValidationException,
)
from app.repositories.demarche_repository import IDemarcheRepository
from app.repositories.evenement_repository import IEvenementRepository, merge_evenement_update
from app.repositories.inscription_repository import IInscriptionRepository
from app.schemas.demarche import DemarcheCreate, StatutDemarche, TypeDemarche
from app.schemas.evenement import (
    EvenementCreate,
    EvenementFilters,
    EvenementRead,
    EvenementUpdate,
    InscriptionRead,
    PublicCible,
    StatutInscription,
)
from app.schemas.user import TypeProfil, UserRead

_PUBLISHER_PROFILES = frozenset({TypeProfil.ADMIN, TypeProfil.PARTENAIRE})


def validation_details(exc: ValidationError) -> list[dict[str, object]]:
    return [{"loc": list(err["loc"]), "msg": err["msg"]} for err in exc.errors()]


class EvenementService:
    """Use cases for the territorial agenda: listing, publication and one-click registration."""

    def __init__(
        self,
        repository: IEvenementRepository,
        inscription_repository: IInscriptionRepository,
        demarche_repository: IDemarcheRepository | None = None,
    ) -> None:
        self._repo = repository
        self._inscriptions = inscription_repository
        self._demarches = demarche_repository

    async def _with_counts(self, evenements: list[EvenementRead]) -> list[EvenementRead]:
        counts = await self._inscriptions.count_active([e.id_evenement for e in evenements])
        return [
            e.model_copy(update={"nb_inscrits": counts.get(e.id_evenement, 0)}) for e in evenements
        ]

    async def list_evenements(self, filters: EvenementFilters | None = None) -> list[EvenementRead]:
        f = filters or EvenementFilters()
        start = datetime.combine(f.date_min, time.min) if f.date_min else None
        end = datetime.combine(f.date_max + timedelta(days=1), time.min) if f.date_max else None
        now = datetime.now()
        needle = f.search.strip().lower() if f.search else ""

        def matches(e: EvenementRead) -> bool:
            searchable = " ".join([e.titre, e.description or "", e.lieu, *e.intervenants]).lower()
            checks = (
                f.type_evenement is None or e.type_evenement == f.type_evenement,
                f.format_evenement is None or e.format_evenement == f.format_evenement,
                f.public_cible is None or e.public_cible in (f.public_cible, PublicCible.TOUS),
                start is None or e.date_debut >= start,
                end is None or e.date_debut < end,
                not f.a_venir or (e.date_fin or e.date_debut) >= now,
                not needle or needle in searchable,
            )
            return all(checks)

        return await self._with_counts([e for e in await self._repo.list_all() if matches(e)])

    async def get_evenement(self, evenement_id: int) -> EvenementRead:
        evenement = await self._repo.get_by_id(evenement_id)
        if evenement is None:
            raise NotFoundException(f"Event with ID '{evenement_id}' not found.")
        return (await self._with_counts([evenement]))[0]

    @staticmethod
    def _ensure_can_modify(evenement: EvenementRead, current_user: UserRead, action: str) -> None:
        is_admin = current_user.type_profil == TypeProfil.ADMIN
        is_creator = evenement.created_by == current_user.id_utilisateur
        if not is_admin and not is_creator:
            raise ForbiddenException(
                f"Only an administrator or the event creator can {action} this event."
            )

    async def create_evenement(
        self, evenement_in: EvenementCreate, current_user: UserRead
    ) -> EvenementRead:
        if current_user.type_profil not in _PUBLISHER_PROFILES:
            raise ForbiddenException(
                "Only administrators and partner structures can publish agenda events."
            )
        return await self._repo.create(evenement_in, created_by=current_user.id_utilisateur)

    async def update_evenement(
        self,
        evenement_id: int,
        evenement_in: EvenementUpdate,
        current_user: UserRead,
    ) -> EvenementRead:
        existing = await self.get_evenement(evenement_id)
        self._ensure_can_modify(existing, current_user, action="modify")
        try:
            merged = merge_evenement_update(existing, evenement_in)
        except ValidationError as exc:
            raise ValidationException(
                "Invalid event update.", details=validation_details(exc)
            ) from exc
        if merged.nb_places_max < existing.nb_inscrits:
            raise ConflictException(
                "nb_places_max cannot be lower than the number of registered participants."
            )
        updated = await self._repo.update(evenement_id, evenement_in)
        if updated is None:  # pragma: no cover - defensive guard
            raise NotFoundException(f"Event with ID '{evenement_id}' not found.")
        return (await self._with_counts([updated]))[0]

    async def delete_evenement(self, evenement_id: int, current_user: UserRead) -> None:
        existing = await self.get_evenement(evenement_id)
        self._ensure_can_modify(existing, current_user, action="delete")
        await self._inscriptions.delete_by_evenement(evenement_id)
        await self._repo.delete(evenement_id)

    async def list_mes_inscriptions(self, current_user: UserRead) -> list[InscriptionRead]:
        return await self._inscriptions.list_by_user(current_user.id_utilisateur)

    async def inscrire(self, evenement_id: int, current_user: UserRead) -> InscriptionRead:
        evenement = await self.get_evenement(evenement_id)
        if evenement.date_debut <= datetime.now():
            raise ValidationException("Registrations are closed: this event has already started.")
        user_id = current_user.id_utilisateur
        if await self._inscriptions.get_active(evenement_id, user_id) is not None:
            raise ConflictException("You are already registered to this event.")
        if evenement.complet:
            raise ConflictException("This event is full.")

        inscription = await self._inscriptions.create(evenement_id, user_id)
        if self._demarches is not None:
            demarche = await self._demarches.create(
                user_id,
                DemarcheCreate(
                    type_demarche=TypeDemarche.INSCRIPTION_EVENEMENT,
                    reference_id=evenement_id,
                ),
            )
            await self._demarches.update_status(demarche.id_demarche, StatutDemarche.VALIDEE)
        return inscription

    async def annuler_inscription(
        self, evenement_id: int, current_user: UserRead
    ) -> InscriptionRead:
        active = await self._inscriptions.get_active(evenement_id, current_user.id_utilisateur)
        if active is None:
            raise NotFoundException("No active registration found for this event.")
        cancelled = await self._inscriptions.update_status(
            active.id_inscription, StatutInscription.ANNULEE
        )
        if cancelled is None:  # pragma: no cover - defensive guard
            raise NotFoundException("No active registration found for this event.")
        return cancelled
