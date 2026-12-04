"""Shared pytest setup for every test in tests/.

One command runs all the offline tests, and exits with code 1 on a failure:

    python -m pytest tests

Live tests call real services: the models, Supabase, or the weather API. They
cost money, and some write test rows to Supabase. They run only when you ask:

    python -m pytest tests --live
"""
import sys
from pathlib import Path

import pytest

# The tests import `app` and `scripts`, so the project root must be on the path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def pytest_addoption(parser):
    parser.addoption("--live", action="store_true", help="Also run the tests that call real services.")


def pytest_configure(config):
    config.addinivalue_line("markers", "live: calls real services; runs only with --live")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--live"):
        return
    skip_live = pytest.mark.skip(reason="calls real services; run with --live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip_live)
