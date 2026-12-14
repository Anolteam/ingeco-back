from abc import ABC, abstractmethod

from app.schemas.mobilite_catalog import (
    DiagnosticMobiliteRead,
    DispositifMobiliteCreate,
    DispositifMobiliteRead,
    PointMobiliteCreate,
    PointMobiliteRead,
    StatutValidationPoint,
)


class IMobiliteCatalogRepository(ABC):
    """Outbound port for mobility territorial points, solidarity devices, and diagnostics."""

    @abstractmethod
    async def list_points(self) -> list[PointMobiliteRead]:
        """List all registered territorial mobility points."""

    @abstractmethod
    async def create_point(
        self,
        point_in: PointMobiliteCreate,
        created_by: int,
        statut_validation: StatutValidationPoint = StatutValidationPoint.VALIDE,
    ) -> PointMobiliteRead:
        """Persist a new mobility point."""

    @abstractmethod
    async def list_points_by_user(self, user_id: int) -> list[PointMobiliteRead]:
        """List mobility points proposed or created by a specific user."""

    @abstractmethod
    async def moderate_point(
        self,
        point_id: int,
        statut_validation: StatutValidationPoint,
        motif_moderation: str | None = None,
    ) -> PointMobiliteRead | None:
        """Update moderation status and reason for a mobility point."""

    @abstractmethod
    async def delete_point(self, point_id: int) -> bool:
        """Delete a mobility point by ID and return whether it existed."""

    @abstractmethod
    async def list_dispositifs(self) -> list[DispositifMobiliteRead]:
        """List all solidarity mobility programs and aids."""

    @abstractmethod
    async def create_dispositif(
        self, dispositif_in: DispositifMobiliteCreate, created_by: int
    ) -> DispositifMobiliteRead:
        """Persist a new solidarity mobility device."""

    @abstractmethod
    async def save_diagnostic(self, diagnostic: DiagnosticMobiliteRead) -> DiagnosticMobiliteRead:
        """Persist a personalized mobility diagnostic for an authenticated user."""

    @abstractmethod
    async def list_diagnostics_by_user(self, user_id: int) -> list[DiagnosticMobiliteRead]:
        """Return personalized diagnostics saved for a given user."""
