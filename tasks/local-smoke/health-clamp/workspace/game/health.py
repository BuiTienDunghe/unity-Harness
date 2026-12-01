from dataclasses import dataclass


def clamp(value, low, high):
    return max(low, min(value, high))


@dataclass
class Health:
    max_health: int
    current: int

    def damage(self, amount):
        if amount < 0:
            raise ValueError("damage must be non-negative")
        self.current = self.current - amount

    def heal(self, amount):
        if amount < 0:
            raise ValueError("heal must be non-negative")
        self.current = clamp(self.current + amount, 0, self.current + amount)

    @property
    def is_dead(self):
        return self.current <= 0
