"""Shared fixtures: a fresh gateway per test, loaded from the
committed config, plus a request builder."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from gatewaykit.config import load_gateway  # noqa: E402


@pytest.fixture
def gateway():
    return load_gateway()


def req(model, text, max_tokens=None, system=None):
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": text})
    request = {"model": model, "messages": messages}
    if max_tokens is not None:
        request["max_tokens"] = max_tokens
    return request
