from collections import Counter


class Counts:
    """How often each address did something in the current stretch of time."""

    def __init__(self, seconds: int, most: int):
        self.seconds, self.most = seconds, most
        self.began, self.seen = 0.0, Counter()

    def is_too_many(self, address: str, now: float) -> bool:
        if now - self.began > self.seconds:
            self.began, self.seen = now, Counter()
        self.seen[address] += 1
        return self.seen[address] > self.most
