"""Shared pytest fixtures for the flow5 bindings."""

from collections.abc import Iterator

import pytest

import flow5


@pytest.fixture(autouse=True)
def fresh_session() -> Iterator[None]:
    """Give every test an empty object database."""
    flow5.reset()
    yield
    flow5.reset()
