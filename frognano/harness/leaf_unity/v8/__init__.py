"""Harness v8 (unity.v8): what a machine can measure is the harness's job, not the model's.

- `patches`: a change to the project as a patch that can be put on another state of it.
- `ledger`: which changes helped, which are kept aside, and which combinations to try (no I/O).
- `engine`: runs the tests while the model thinks, tries the combinations, keeps the best state.
- `toolset`: the four tools the model sees, and what a call by another name means.
- `compile_help`: what a C# compile error needs to be repaired: the line, and the right call.
- `messages`: every sentence the model is told.
- `environment`: the Leaf environment that puts them together.

Design and reasons: docs/harness-v8-plan.md, section 0.
"""
