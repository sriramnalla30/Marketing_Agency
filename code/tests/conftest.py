"""Shared fixtures. The dataset location follows DATASET_DIR, else the repository layout."""
import sys
from pathlib import Path

import pytest

CODE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE_DIR))


@pytest.fixture(autouse=True)
def offline_suite(request, monkeypatch):
    """No test, and no process a test starts, may call a paid model. Tests marked live are the exception."""
    if "live" not in request.keywords:
        monkeypatch.setenv("CAMPAIGN_AGENT_OFFLINE", "1")


@pytest.fixture(scope="session")
def dataset_dir():
    from campaign_agent import config

    return config.require_dataset(config.resolve_paths().dataset_dir)


@pytest.fixture(scope="session")
def store(dataset_dir):
    from campaign_agent.data.store import EvidenceStore

    return EvidenceStore(dataset_dir)
