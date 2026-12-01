import sys

sys.path.insert(0, ".")
from game.health import Health, clamp  # noqa: E402

h = Health(max_health=10, current=3)
h.damage(5)
assert h.current == 0
h = Health(max_health=10, current=8)
h.heal(5)
assert h.current == 10, h.current
h = Health(max_health=10, current=4)
h.damage(4)
assert h.current == 0 and h.is_dead
h.heal(3)
assert h.current == 3 and not h.is_dead
assert clamp(5, 0, 3) == 3 and clamp(-1, 0, 3) == 0
try:
    h.damage(-1)
    raise SystemExit("negative damage accepted")
except ValueError:
    pass
print("hidden tests passed")
