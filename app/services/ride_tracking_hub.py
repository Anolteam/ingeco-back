import asyncio
import contextlib
from dataclasses import dataclass
from datetime import UTC, datetime

from app.schemas.mobilite_transport import TrajetSuiviLiveRead


@dataclass(frozen=True)
class LiveDriverPosition:
    """Latest GPS position pushed by a solidarity driver for an active ride."""

    latitude: float
    longitude: float
    heading: float | None
    speed_kmh: float | None
    updated_at: datetime


class RideTrackingHub:
    """In-memory pub/sub channel hub for per-ride SSE live tracking updates."""

    MAX_POSITION_TTL_SECONDS = 900  # 15 min RGPD storage limitation in RAM

    def __init__(self) -> None:
        self._positions: dict[int, LiveDriverPosition] = {}
        self._subscribers: dict[int, set[asyncio.Queue[TrajetSuiviLiveRead]]] = {}

    def set_position(
        self,
        trajet_id: int,
        latitude: float,
        longitude: float,
        heading: float | None = None,
        speed_kmh: float | None = None,
    ) -> LiveDriverPosition:
        position = LiveDriverPosition(
            latitude=latitude,
            longitude=longitude,
            heading=heading,
            speed_kmh=speed_kmh,
            updated_at=datetime.now(UTC),
        )
        self._positions[trajet_id] = position
        return position

    def get_position(self, trajet_id: int) -> LiveDriverPosition | None:
        position = self._positions.get(trajet_id)
        if position is None:
            return None
        age_seconds = (datetime.now(UTC) - position.updated_at).total_seconds()
        if age_seconds > self.MAX_POSITION_TTL_SECONDS:
            self._positions.pop(trajet_id, None)
            return None
        return position

    def clear_position(self, trajet_id: int) -> None:
        self._positions.pop(trajet_id, None)

    def subscribe(self, trajet_id: int, maxsize: int = 16) -> asyncio.Queue[TrajetSuiviLiveRead]:
        queue: asyncio.Queue[TrajetSuiviLiveRead] = asyncio.Queue(maxsize=maxsize)
        self._subscribers.setdefault(trajet_id, set()).add(queue)
        return queue

    def unsubscribe(
        self,
        trajet_id: int,
        queue: asyncio.Queue[TrajetSuiviLiveRead],
    ) -> None:
        room = self._subscribers.get(trajet_id)
        if not room:
            return
        room.discard(queue)
        if not room:
            self._subscribers.pop(trajet_id, None)

    def publish(self, snapshot: TrajetSuiviLiveRead) -> None:
        room = self._subscribers.get(snapshot.id_trajet)
        if not room:
            return
        for queue in list(room):
            if queue.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            queue.put_nowait(snapshot)

    def subscriber_count(self, trajet_id: int) -> int:
        return len(self._subscribers.get(trajet_id, ()))


_global_tracking_hub = RideTrackingHub()


def get_ride_tracking_hub() -> RideTrackingHub:
    """Provide the shared RideTrackingHub instance for FastAPI DI."""
    return _global_tracking_hub
