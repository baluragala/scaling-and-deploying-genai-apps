"""Bedrock connectivity tests. Real network calls; hit your AWS account."""
import pytest

from backend import bedrock


def test_embed_returns_1024_dims():
    v = bedrock.embed("How many vacation days do new hires get?")
    assert isinstance(v, list)
    assert len(v) == 1024
    assert all(isinstance(x, float) for x in v[:10])


def test_generate_returns_text_and_usage():
    text, usage = bedrock.generate(
        system="You are a terse assistant.",
        user="Reply with exactly: PONG",
        max_tokens=20,
        temperature=0.0,
    )
    assert isinstance(text, str) and len(text) > 0
    assert "inputTokens" in usage and usage["inputTokens"] > 0
    assert "outputTokens" in usage and usage["outputTokens"] > 0
