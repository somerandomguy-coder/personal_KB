"""Shared test configuration."""

import pytest


@pytest.fixture(autouse=True)
def _enable_hipporag(monkeypatch: pytest.MonkeyPatch) -> None:
    """Most tests exercise the experimental HippoRAG projection, which is off by default.

    Tests of the default configuration delete this variable themselves.
    """
    monkeypatch.setenv("PKB_ENABLE_HIPPORAG", "1")
