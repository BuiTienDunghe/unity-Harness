"""Leaf-Local: make Leaf's context-token counter explicit before a run.

Leaf counts context tokens with ``FROGNANO_TOKENIZER`` or, when that is unset,
the served model name, trying a Hugging Face tokenizer, then tiktoken, then a
bytes/4 estimate on the JSON-serialised messages. Upstream serves Hugging Face
ids, so the first branch works there. Ollama serves tags such as
``qwen3.5-4b-32k-fn``; both lookups fail and every count silently becomes the
bytes/4 estimate, which is what the ``max_context_len`` stop then uses
(Phase 0c, 2026-12-01).

This module does not change how Leaf counts. It lets an eval config name the
tokenizer (``model.tokenizer``), exports it as ``FROGNANO_TOKENIZER`` for the
run, probes which branch Leaf will take, warns when that is the estimate, and
returns a label recorded in ``summary.json``.
"""

from __future__ import annotations

import logging
import os

from frognano.config import ModelConfig

logger = logging.getLogger(__name__)

ENV_VAR = "FROGNANO_TOKENIZER"
ESTIMATE = "bytes/4 estimate"


def configure_token_counter(model: ModelConfig) -> str:
    """Export ``model.tokenizer`` and return the counter Leaf will use."""
    if model.tokenizer:
        previous = os.environ.get(ENV_VAR, "").strip()
        if previous and previous != model.tokenizer:
            logger.warning(
                "model.tokenizer %r overrides %s=%r for this run",
                model.tokenizer,
                ENV_VAR,
                previous,
            )
        os.environ[ENV_VAR] = model.tokenizer
    tokenizer_id = os.environ.get(ENV_VAR, "").strip() or model.name
    label = describe_token_counter(tokenizer_id)
    if label == ESTIMATE:
        logger.warning(
            "No Hugging Face tokenizer or tiktoken encoding loads for %r: context "
            "token counts (and the max_context_len stop) use a bytes/4 estimate. "
            "Set model.tokenizer or %s to the served model's tokenizer id.",
            tokenizer_id,
            ENV_VAR,
        )
    else:
        logger.info("Context tokens counted with %s", label)
    return label


def describe_token_counter(tokenizer_id: str) -> str:
    # Same loaders, same order, same caches as Leaf's _count_message_tokens.
    from frognano.harness.leaf.agent import (
        _load_huggingface_tokenizer,
        _load_tiktoken_encoding,
    )

    if _load_huggingface_tokenizer(tokenizer_id) is not None:
        return f"huggingface:{tokenizer_id}"
    if _load_tiktoken_encoding(tokenizer_id) is not None:
        return f"tiktoken:{tokenizer_id}"
    return ESTIMATE
