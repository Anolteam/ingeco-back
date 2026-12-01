from collections.abc import Callable
from contextlib import closing
from datetime import date, datetime
from typing import Any


def parse_naive_datetime(raw: Any) -> datetime | None:
    """Parse a MySQL DATETIME value (or ISO string) into a naive local datetime."""
    match raw:
        case datetime():
            return raw.astimezone().replace(tzinfo=None) if raw.tzinfo is not None else raw
        case date():
            return datetime(raw.year, raw.month, raw.day)
        case str() if raw:
            return parse_naive_datetime(datetime.fromisoformat(raw))
        case _:
            return None


class MySQLRepositoryBase:
    """Shared connection handling for MySQL adapters (read and transactional write)."""

    def __init__(self, connection_factory: Callable[[], Any]) -> None:
        self._connection_factory = connection_factory

    def _run_read(self, query: str, params: tuple[Any, ...], *, many: bool) -> Any:
        with closing(self._connection_factory()) as conn, closing(conn.cursor()) as cursor:
            cursor.execute(query, params)
            return cursor.fetchall() if many else cursor.fetchone()

    def _run_write(self, action: Callable[[Any], Any]) -> Any:
        conn = self._connection_factory()
        try:
            with closing(conn.cursor()) as cursor:
                result = action(cursor)
            conn.commit()
            return result
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
