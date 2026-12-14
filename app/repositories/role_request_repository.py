from abc import ABC, abstractmethod
from datetime import UTC, datetime

from app.schemas.role_request import (
    RoleRequestCreate,
    RoleRequestRead,
    StatutRoleRequest,
)
from app.schemas.user import UserRead


class IRoleRequestRepository(ABC):
    """Outbound port for user-to-chauffeur/partenaire role-upgrade requests."""

    @abstractmethod
    async def create(self, payload: RoleRequestCreate, user: UserRead) -> RoleRequestRead:
        """Persist a new pending role-upgrade request."""

    @abstractmethod
    async def get_by_id(self, request_id: int) -> RoleRequestRead | None:
        """Retrieve a role-upgrade request by ID."""

    @abstractmethod
    async def list_by_user(self, user_id: int) -> list[RoleRequestRead]:
        """List all role-upgrade requests submitted by a user."""

    @abstractmethod
    async def list_all(self, statut: StatutRoleRequest | None = None) -> list[RoleRequestRead]:
        """List all role-upgrade requests, optionally filtered by status."""

    @abstractmethod
    async def update_decision(
        self,
        request_id: int,
        statut: StatutRoleRequest,
        commentaire_moderation: str | None,
    ) -> RoleRequestRead | None:
        """Record a moderation decision and decision timestamp."""


class InMemoryRoleRequestRepository(IRoleRequestRepository):
    """In-memory adapter for role-upgrade requests."""

    def __init__(self) -> None:
        self._items: dict[int, RoleRequestRead] = {}
        self._next_id = 1

    async def create(self, payload: RoleRequestCreate, user: UserRead) -> RoleRequestRead:
        req_id = self._next_id
        self._next_id += 1
        record = RoleRequestRead(
            id_demande=req_id,
            id_utilisateur=user.id_utilisateur,
            nom_utilisateur=f"{user.prenom} {user.nom}".strip(),
            email_utilisateur=user.email,
            role_actuel=user.type_profil,
            role_souhaite=payload.role_souhaite,
            motivation=payload.motivation,
            offre_proposee=payload.offre_proposee,
            structure_nom=payload.structure_nom,
            telephone_contact=payload.telephone_contact,
            statut=StatutRoleRequest.EN_ATTENTE,
            commentaire_moderation=None,
            date_creation=datetime.now(UTC),
            date_decision=None,
        )
        self._items[req_id] = record
        return record

    async def get_by_id(self, request_id: int) -> RoleRequestRead | None:
        return self._items.get(request_id)

    async def list_by_user(self, user_id: int) -> list[RoleRequestRead]:
        items = [r for r in self._items.values() if r.id_utilisateur == user_id]
        return sorted(items, key=lambda r: r.id_demande, reverse=True)

    async def list_all(self, statut: StatutRoleRequest | None = None) -> list[RoleRequestRead]:
        items = list(self._items.values())
        if statut is not None:
            items = [r for r in items if r.statut == statut]
        return sorted(items, key=lambda r: r.id_demande, reverse=True)

    async def update_decision(
        self,
        request_id: int,
        statut: StatutRoleRequest,
        commentaire_moderation: str | None,
    ) -> RoleRequestRead | None:
        existing = self._items.get(request_id)
        if existing is None:
            return None
        updated = existing.model_copy(
            update={
                "statut": statut,
                "commentaire_moderation": commentaire_moderation,
                "date_decision": datetime.now(UTC),
            }
        )
        self._items[request_id] = updated
        return updated


_global_role_request_repo = InMemoryRoleRequestRepository()


def get_role_request_repository() -> IRoleRequestRepository:
    return _global_role_request_repo
