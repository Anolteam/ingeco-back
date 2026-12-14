from datetime import UTC, datetime

from app.core.config import settings
from app.core.exceptions import ConflictException
from app.repositories.mysql_user_repository import MySQLUserRepository, open_mysql_connection
from app.repositories.user_repository import IUserRepository, build_user_record, merge_user_update
from app.schemas.user import TypeProfil, UserRecord, UserRegister, UserUpdate


class InMemoryUserRepository(IUserRepository):
    """In-memory user store implementing IUserRepository for testing and local dev."""

    def __init__(self) -> None:
        self._items: dict[int, UserRecord] = {}
        self._next_id: int = 1

    async def get_by_id(self, user_id: int) -> UserRecord | None:
        return self._items.get(user_id)

    async def get_by_email(self, email: str) -> UserRecord | None:
        normalized = email.strip().lower()
        for user in self._items.values():
            if user.email == normalized:
                return user
        return None

    async def create(self, user_in: UserRegister, password_hash: str) -> UserRecord:
        if await self.get_by_email(user_in.email) is not None:
            raise ConflictException("Email already registered")

        user_id = self._next_id
        self._next_id += 1
        record = build_user_record(
            user_id=user_id,
            user_in=user_in,
            password_hash=password_hash,
            created_date=datetime.now(UTC).date(),
        )
        self._items[user_id] = record
        return record

    async def update(self, user_id: int, user_in: UserUpdate) -> UserRecord | None:
        existing = self._items.get(user_id)
        if existing is None:
            return None

        updated = merge_user_update(existing, user_in)
        self._items[user_id] = updated
        return updated

    async def update_password(self, user_id: int, password_hash: str) -> bool:
        existing = self._items.get(user_id)
        if existing is None:
            return False

        self._items[user_id] = existing.model_copy(update={"mot_de_passe_hash": password_hash})
        return True

    async def set_role_by_email(self, email: str, role: TypeProfil) -> UserRecord | None:
        existing = await self.get_by_email(email)
        if existing is None:
            return None
        updated = existing.model_copy(update={"type_profil": role})
        self._items[existing.id_utilisateur] = updated
        return updated

    async def delete(self, user_id: int) -> bool:
        if user_id in self._items:
            del self._items[user_id]
            return True
        return False


_global_user_repo = InMemoryUserRepository()


def get_user_repository() -> IUserRepository:
    if settings.DATABASE_HOST:
        return MySQLUserRepository(connection_factory=open_mysql_connection)
    return _global_user_repo
