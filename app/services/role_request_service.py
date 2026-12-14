from app.core.exceptions import ConflictException, ForbiddenException, NotFoundException
from app.repositories.role_request_repository import IRoleRequestRepository
from app.repositories.user_repository import IUserRepository
from app.schemas.role_request import (
    RoleRequestCreate,
    RoleRequestDecision,
    RoleRequestRead,
    StatutRoleRequest,
)
from app.schemas.user import TypeProfil, UserRead

_REVIEWER_ROLES = frozenset({TypeProfil.MODERATEUR, TypeProfil.ADMIN})


class RoleRequestService:
    """Use cases for usager role-upgrade requests and moderator/admin reviews."""

    def __init__(
        self,
        repository: IRoleRequestRepository,
        user_repository: IUserRepository,
    ) -> None:
        self._repo = repository
        self._users = user_repository

    async def submit_request(
        self, payload: RoleRequestCreate, current_user: UserRead
    ) -> RoleRequestRead:
        if current_user.type_profil != TypeProfil.USAGER:
            raise ForbiddenException(
                "Seuls les comptes usager peuvent demander une évolution vers chauffeur "
                "ou partenaire."
            )
        existing = await self._repo.list_by_user(current_user.id_utilisateur)
        if any(
            req.statut == StatutRoleRequest.EN_ATTENTE
            and req.role_souhaite == payload.role_souhaite
            for req in existing
        ):
            raise ConflictException(
                f"Une demande pour le rôle « {payload.role_souhaite.value} » est déjà en attente."
            )
        return await self._repo.create(payload, current_user)

    async def list_my_requests(self, current_user: UserRead) -> list[RoleRequestRead]:
        return await self._repo.list_by_user(current_user.id_utilisateur)

    async def list_all_requests(
        self,
        current_user: UserRead,
        statut: StatutRoleRequest | None = None,
    ) -> list[RoleRequestRead]:
        if current_user.type_profil not in _REVIEWER_ROLES:
            raise ForbiddenException(
                "Consultation des demandes réservée aux modérateurs et administrateurs."
            )
        return await self._repo.list_all(statut=statut)

    async def decide_request(
        self,
        request_id: int,
        decision: RoleRequestDecision,
        current_user: UserRead,
    ) -> RoleRequestRead:
        if current_user.type_profil not in _REVIEWER_ROLES:
            raise ForbiddenException(
                "Validation des demandes réservée aux modérateurs et administrateurs."
            )
        existing = await self._repo.get_by_id(request_id)
        if existing is None:
            raise NotFoundException(f"Demande '{request_id}' introuvable.")
        if existing.statut != StatutRoleRequest.EN_ATTENTE:
            raise ConflictException("Cette demande a déjà été traitée.")

        updated = await self._repo.update_decision(
            request_id,
            decision.statut,
            decision.commentaire_moderation,
        )
        if updated is None:  # pragma: no cover - defensive guard
            raise NotFoundException(f"Demande '{request_id}' introuvable.")

        if decision.statut == StatutRoleRequest.APPROUVEE:
            await self._users.set_role_by_email(
                existing.email_utilisateur,
                TypeProfil(existing.role_souhaite.value),
            )
        return updated
