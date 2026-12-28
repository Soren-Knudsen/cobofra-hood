"""Run the tests. Home Assistant 2026.12 must be imported before pytest's plugins."""

import sys

import homeassistant  # noqa: F401
import pytest

sys.exit(pytest.main(["-c", "tests_ha/pytest.ini", "tests_ha", "-p", "no:cacheprovider", "--timeout", "30", *sys.argv[1:]]))
