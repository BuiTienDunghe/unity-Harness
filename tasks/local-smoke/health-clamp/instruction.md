In this small game model, taking damage sometimes leaves a character with negative
health, and healing can push health above the maximum. `python3 test_health.py` shows
one failing case. Health must always stay between 0 and `max_health` (inclusive).
Fix the game logic so all tests pass. Do not edit the tests.
