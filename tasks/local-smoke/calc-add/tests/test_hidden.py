import sys

sys.path.insert(0, ".")
from src.calc import add, mul, sub  # noqa: E402

assert add(2, 3) == 5
assert add(-4, 1) == -3
assert add(0.5, 0.25) == 0.75
assert sub(5, 3) == 2
assert mul(-2, 3) == -6
print("hidden tests passed")
