"""Fixtures: two weeks of flat telemetry (level 100, sd 1) to learn a baseline from."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from omen.config import MINUTES_PER_DAY, EngineParams, EngineSettings
from omen.detectors import SeasonalBaseline

from helpers import LEVEL

DAYS = 14


@pytest.fixture
def settings() -> EngineSettings:
    return replace(EngineSettings(), baseline_min_samples=30)


@pytest.fixture
def params() -> EngineParams:
    return EngineParams(z_ticket=4.0, persist_minutes=5, z_page=6.0, z_extreme=10.0, ew_horizon_min=0)


@pytest.fixture
def history() -> np.ndarray:
    rng = np.random.default_rng(0)
    return LEVEL + rng.normal(0.0, 1.0, size=(DAYS * MINUTES_PER_DAY, 3))


@pytest.fixture
def baseline(history: np.ndarray, settings: EngineSettings) -> SeasonalBaseline:
    return SeasonalBaseline.fit(history, np.arange(len(history)), settings)
