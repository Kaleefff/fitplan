"""Sync (B-27) invariants hold under `python -O` too: a broken one is an error, never a
continuation with None."""

import asyncio
import uuid
from types import SimpleNamespace

import pytest

from app.services.sync import SyncService


class _NoRow:
    async def lookup(self, *_: object) -> None:
        return None


def test_a_row_missing_after_its_write_is_an_error_not_none():
    service = SyncService(None, None, None, None)
    stores = SimpleNamespace(sync=_NoRow())
    item = SimpleNamespace(entity="workout", client_uuid=uuid.uuid4())

    # RuntimeError, not AssertionError: an assert is gone under python -O
    with pytest.raises(RuntimeError, match="written in this transaction"):
        asyncio.run(service._applied(stores, 1, item))
