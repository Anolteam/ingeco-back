from abc import ABC, abstractmethod

from app.schemas.user import UserRecord, UserRegister


class IUserRepository(ABC):
    @abstractmethod
    async def get_by_id(self, user_id: int) -> UserRecord | None:
        pass

    @abstractmethod
    async def get_by_email(self, email: str) -> UserRecord | None:
        pass

    @abstractmethod
    async def create(self, user_in: UserRegister, password_hash: str) -> UserRecord:
        pass


# Alias for clean architecture conventions
UserRepository = IUserRepository
