"""Leaf-Local: make Leaf's context-token counter explicit before a run.

Leaf counts context tokens with ``FROGNANO_TOKENIZER`` or, when that is unset,
the served model name, trying a Hugging Face tokenizer, then tiktoken, then a
bytes/4 estimate on the JSON-serialised messages. Upstream serves Hugging Face
ids, so the first branch works there. Ollama serves tags such as
``qwen3.5-4b-32k-fn``; both lookups fail and every count silently becomes the
bytes/4 estimate, which is what the ``max_context_len`` stop then uses
(Phase 0c, 2026-12-01).

This module does not change how Leaf counts. It lets an eval config name the
tokenizer (``model.tokenizer``), falls back to a short table of verified Ollama
tags, exports it as ``FROGNANO_TOKENIZER`` for the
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

# Ollama tag prefix -> Hugging Face tokenizer id, for the local models whose
# vocabulary was checked id by id against the GGUF served by Ollama (Phase 0d,
# PC, 2026-12-02): Qwen 248077/248077 ids equal (rev 851bf6e8), Spark
# 131072/131072 (rev dd52a1a7). Used only for client "ollama" when neither
# model.tokenizer nor FROGNANO_TOKENIZER is set.
# Qwen3.5-2B (Ollama qwen3.5:2b, checked 2026-12-04 the same way against the
# Qwen3.5-4B tokenizer): ids 0-248069 equal; the 7 audio/TTS special tokens
# 248070-248076 are padding in that GGUF. Text-only chats never produce them,
# so the 4B tokenizer counts this model's context exactly.
# FrogNano-4B (microsoft/FrogNano-4B-2609, rev 1844d060) ships the same
# tokenizer.json and chat template as Qwen3.5-4B, byte for byte; its GGUF
# (converted with llama.cpp b12800, 2026-12-04) matches 248077/248077 ids.
OLLAMA_TOKENIZERS = {
    "qwen3.5:4b": "Qwen/Qwen3.5-4B",
    "qwen3.5-4b": "Qwen/Qwen3.5-4B",
    "qwen3.5:2b": "Qwen/Qwen3.5-4B",
    "qwen3.5-2b": "Qwen/Qwen3.5-4B",
    "frognano-4b": "Qwen/Qwen3.5-4B",
    "sparkllm/spark-x2.6-4b": "XHToken/Spark-X2.6-4B",
    "spark-x2.6-4b": "XHToken/Spark-X2.6-4B",
}


def known_ollama_tokenizer(tag: str) -> str | None:
    name = tag.strip().lower()
    for prefix, tokenizer_id in OLLAMA_TOKENIZERS.items():
        if name == prefix or name.startswith((prefix + "-", prefix + ":")):
            return tokenizer_id
    return None


def configure_token_counter(model: ModelConfig) -> str:
    """Export ``model.tokenizer`` and return the counter Leaf will use."""
    tokenizer = model.tokenizer
    if not tokenizer and model.client == "ollama" and not os.environ.get(ENV_VAR):
        tokenizer = known_ollama_tokenizer(model.name)
    if tokenizer:
        previous = os.environ.get(ENV_VAR, "").strip()
        if previous and previous != tokenizer:
            logger.warning(
                "model.tokenizer %r overrides %s=%r for this run",
                tokenizer,
                ENV_VAR,
                previous,
            )
        os.environ[ENV_VAR] = tokenizer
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
