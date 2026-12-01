from game.health import Health

h = Health(max_health=10, current=3)
h.damage(5)
assert h.current == 0, h.current
assert h.is_dead
print("visible tests passed")
