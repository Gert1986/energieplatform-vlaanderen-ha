"""
test_stuur.py
~~~~~~~~~~~~~

`custom_components/sef/stuur.py` (sinds 0.23.0): harde grenzen, rustig sturen en de terugmelding, via de
zelfcontrole van de module.

:copyright: (c) 2026 Gert Botte
:license: MIT, zie LICENSE
"""
from __future__ import annotations

import pytest

pytest.importorskip("homeassistant")
from custom_components.sef import stuur  # noqa: E402


def test_stuurregels():
    stuur._demo()
