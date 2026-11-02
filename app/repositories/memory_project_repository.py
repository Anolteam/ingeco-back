import uuid
from datetime import UTC, datetime

from app.repositories.project_repository import IProjectRepository
from app.schemas.project import ProjectCreate, ProjectRead, ProjectUpdate


class InMemoryProjectRepository(IProjectRepository):
    """Thread-safe in-memory store for demonstration / testing."""

    def __init__(self):
        self._items: dict[str, ProjectRead] = {}
        # Seed an initial sample project
        sample_id = "proj-1"
        now = datetime.now(UTC)
        self._items[sample_id] = ProjectRead(
            id=sample_id,
            title="Projet Ingeco Démo",
            description="Exemple d'initialisation Clean Architecture",
            status="active",
            created_at=now,
            updated_at=now,
        )

    async def list_all(self) -> list[ProjectRead]:
        return list(self._items.values())

    async def get_by_id(self, project_id: str) -> ProjectRead | None:
        return self._items.get(project_id)

    async def create(self, project_in: ProjectCreate) -> ProjectRead:
        project_id = str(uuid.uuid4())
        now = datetime.now(UTC)
        project = ProjectRead(
            id=project_id,
            title=project_in.title,
            description=project_in.description,
            status=project_in.status,
            created_at=now,
            updated_at=now,
        )
        self._items[project_id] = project
        return project

    async def update(self, project_id: str, project_in: ProjectUpdate) -> ProjectRead | None:
        existing = self._items.get(project_id)
        if not existing:
            return None

        update_data = project_in.model_dump(exclude_unset=True)
        updated = existing.model_copy(
            update={
                **update_data,
                "updated_at": datetime.now(UTC),
            }
        )
        self._items[project_id] = updated
        return updated

    async def delete(self, project_id: str) -> bool:
        if project_id in self._items:
            del self._items[project_id]
            return True
        return False


_global_repo = InMemoryProjectRepository()


def get_project_repository() -> IProjectRepository:
    return _global_repo
