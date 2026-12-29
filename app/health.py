"""Remembers what has been failing, so a broken service gets a rest and the console can say so."""

from time import monotonic

from app.models import utc_now

STOP_AFTER = 3
REST_SECONDS = 30
# With nobody trying, an old failure says nothing about now.
OLD_AFTER_SECONDS = 600
PHONE = "phone tools"
ONE_CALL = "call "
BACKUP = "backup chat"
OWN_VOICE = "own voice"
AGENT = "managed agent"


class Health:
    def __init__(self, clock=monotonic):
        self._clock = clock
        self._failures: dict[str, tuple[int, float]] = {}
        # When the phone tools first and last failed, until it is written down.
        self.phone_trouble = None

    def failed(self, name: str) -> int:
        """Returns how many times in a row it has failed now."""
        in_a_row = self._failures.get(name, (0, 0))[0] + 1
        self._failures[name] = in_a_row, self._clock()
        if name == PHONE:
            began = self.phone_trouble[0] if self.phone_trouble else utc_now()
            self.phone_trouble = began, utc_now()
        return in_a_row

    def worked(self, name: str) -> None:
        self._failures.pop(name, None)

    def is_resting(self, name: str) -> bool:
        in_a_row, at = self._failures.get(name, (0, 0))
        return in_a_row >= STOP_AFTER and self._clock() - at < REST_SECONDS

    def trouble(self) -> str:
        """What the console should say is not working. While the backup answers, that is only the main model."""
        now = self._clock()
        recent = {name: times for name, (times, at) in self._failures.items() if now - at < OLD_AFTER_SECONDS}
        if PHONE in recent:
            return "phone"
        broken = [name for name, times in recent.items() if times >= STOP_AFTER and not name.startswith((ONE_CALL, OWN_VOICE, AGENT))]
        if broken == ["chat"]:
            return "backup"
        return "sarvam" if broken else ""
