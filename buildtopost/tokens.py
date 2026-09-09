"""Token counting using tiktoken with cl100k_base encoding."""

from __future__ import annotations

import tiktoken

_ENCODING_NAME = "cl100k_base"
_encoder: tiktoken.Encoding | None = None


def _get_encoder() -> tiktoken.Encoding:
    global _encoder
    if _encoder is None:
        _encoder = tiktoken.get_encoding(_ENCODING_NAME)
    return _encoder


def count_tokens(text: str, model: str = "") -> int:  # noqa: ARG001 — model param reserved
    """Return the number of tokens in *text* using cl100k_base encoding.

    The *model* parameter is accepted for API compatibility but ignored — cl100k_base
    is used unconditionally since it matches GPT-4 / Claude / most modern models closely
    enough for budget estimation purposes.
    """
    encoder = _get_encoder()
    return len(encoder.encode(text))
