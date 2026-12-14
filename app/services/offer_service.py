from app.core.exceptions import ForbiddenException, NotFoundException
from app.repositories.offer_repository import IOfferRepository
from app.schemas.offer import OfferCreate, OfferRead, OfferUpdate, TypeContrat
from app.schemas.user import TypeProfil, UserRead


class OfferService:
    """Application use cases and role-based access control for employment offers."""

    def __init__(self, repository: IOfferRepository) -> None:
        self._repo = repository

    async def list_offers(
        self,
        type_contrat: TypeContrat | None = None,
        localisation: str | None = None,
        search: str | None = None,
    ) -> list[OfferRead]:
        offers = await self._repo.list_all()
        loc_filter = localisation.strip().lower() if localisation else ""
        search_filter = search.strip().lower() if search else ""

        return [
            offer
            for offer in offers
            if self._matches_filters(offer, type_contrat, loc_filter, search_filter)
        ]

    @staticmethod
    def _matches_filters(
        offer: OfferRead,
        type_contrat: TypeContrat | None,
        loc_filter: str,
        search_filter: str,
    ) -> bool:
        if type_contrat is not None and offer.type_contrat != type_contrat:
            return False
        if loc_filter and loc_filter not in offer.localisation.lower():
            return False
        if search_filter:
            searchable = " ".join(
                [
                    offer.intitule_poste,
                    offer.description,
                    offer.nom_entreprise,
                    offer.localisation,
                    *offer.tags,
                ]
            ).lower()
            if search_filter not in searchable:
                return False
        return True

    @staticmethod
    def _ensure_can_modify(offer: OfferRead, current_user: UserRead, action: str) -> None:
        is_privileged = current_user.type_profil in (TypeProfil.ADMIN, TypeProfil.MODERATEUR)
        is_creator = offer.created_by == current_user.id_utilisateur
        if not is_privileged and not is_creator:
            raise ForbiddenException(
                f"Only an administrator, moderator, or the offer creator can {action} "
                "this employment offer."
            )

    async def get_offer(self, offer_id: int) -> OfferRead:
        offer = await self._repo.get_by_id(offer_id)
        if offer is None:
            raise NotFoundException(f"Employment offer with ID '{offer_id}' not found.")
        return offer

    async def create_offer(self, offer_in: OfferCreate, current_user: UserRead) -> OfferRead:
        if current_user.type_profil not in (TypeProfil.ADMIN, TypeProfil.PARTENAIRE):
            raise ForbiddenException(
                "Only administrators and partner structures can create employment offers."
            )
        return await self._repo.create(offer_in, created_by=current_user.id_utilisateur)

    async def update_offer(
        self,
        offer_id: int,
        offer_in: OfferUpdate,
        current_user: UserRead,
    ) -> OfferRead:
        existing = await self.get_offer(offer_id)
        self._ensure_can_modify(existing, current_user, action="modify")
        updated = await self._repo.update(offer_id, offer_in)
        if updated is None:  # pragma: no cover - defensive guard
            raise NotFoundException(f"Employment offer with ID '{offer_id}' not found.")
        return updated

    async def delete_offer(self, offer_id: int, current_user: UserRead) -> None:
        existing = await self.get_offer(offer_id)
        self._ensure_can_modify(existing, current_user, action="delete")
        await self._repo.delete(offer_id)
