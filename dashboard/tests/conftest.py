import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest


@pytest.fixture(autouse=True)
def _reset_outage_memo():
    from dg import delta_client
    delta_client._DOWN.clear()
    yield
    delta_client._DOWN.clear()


@pytest.fixture(autouse=True)
def _online_by_default(monkeypatch):
    """Tests start with offline mode OFF, whatever the shell or the running app set; tests that need it set it."""
    monkeypatch.delenv("DG_OFFLINE", raising=False)
