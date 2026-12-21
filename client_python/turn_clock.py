"""Client-side display clock; the server remains authoritative for timeouts."""

import math
import time
from collections.abc import Callable


class TurnClock:
    def __init__(self, now: Callable[[], float] = time.monotonic) -> None:
        self._now = now
        self._deadline: float | None = None
        self._frozen: float | None = None

    def reset(self, seconds: int) -> None:
        self._frozen = None
        self._deadline = self._now() + seconds if seconds > 0 else None

    def freeze(self) -> None:
        if self._deadline is not None:
            self._frozen = max(0.0, self._deadline - self._now())
            self._deadline = None

    def resume(self) -> None:
        if self._frozen is not None:
            self._deadline = self._now() + self._frozen
            self._frozen = None

    def remaining_seconds(self) -> int | None:
        if self._frozen is not None:
            return math.ceil(self._frozen)
        if self._deadline is None:
            return None
        return math.ceil(max(0.0, self._deadline - self._now()))
