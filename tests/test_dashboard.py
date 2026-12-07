"""The static dashboard is generated from results/ files alone and is fully self-contained."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from omen.dashboard import DATA_PLACEHOLDER, write_dashboard


def _write_minimal_results(directory: Path) -> None:
    app_row = {
        "app": "A",
        "pilot": True,
        "legacy_per_day": 900.0,
        "omen_per_day": 2.5,
        "nonactionable_reduction": 0.99,
        "legacy_false_pages_per_day": 1.4,
        "omen_false_pages_per_day": 0.2,
        "majors": 3,
        "legacy_majors_paged": 3,
        "omen_majors_paged": 3,
        "omen_minor_recall": 0.97,
        "minors": 30,
        "extra_missed_vs_legacy": 0,
    }
    metrics = {
        "pilot_apps": ["A"],
        "chosen_params": {"z_ticket": 3.0},
        "shadow_test": [app_row],
        "checklist": [{"item": "O1 noise down", "passed": True, "evidence": "A 99%"}],
    }
    (directory / "metrics.json").write_text(json.dumps(metrics), encoding="utf-8")
    pd.DataFrame(
        {
            "app": ["A", "A"],
            "system": ["legacy", "Omen"],
            "kind": ["useful first notification"] * 2,
            "lead_min": [2.0, 9.0],
        }
    ).to_csv(directory / "warning_times.csv", index=False)
    pd.DataFrame(
        {"offset_min": [-2, -1, 0], "phase": ["precursor", "precursor", "impact"], "cpu": [1.0, 2.0, 9.0]}
        | {"latency": [0.5, 1.5, 12.0], "error_rate": [0.2, 0.9, 15.0]}
    ).to_csv(directory / "timeline_metrics.csv", index=False)
    pd.DataFrame(
        [{"offset_min": -1, "system": "Omen", "severity": 1, "kind": "open", "detector": "early-warning"}]
    ).to_csv(directory / "timeline_events.csv", index=False)


def test_dashboard_is_generated_self_contained_and_labelled(tmp_path: Path) -> None:
    _write_minimal_results(tmp_path)
    html = write_dashboard(tmp_path).read_text(encoding="utf-8")
    assert (tmp_path / "dashboard.html").is_file()
    assert DATA_PLACEHOLDER not in html  # data was injected
    assert "simulated data" in html.lower()
    assert "<script src" not in html and "<link" not in html  # no CDN or external assets
    assert '"omen": "2.5"' in html  # a headline KPI made it in


def test_dashboard_fails_loudly_without_results(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="run_all"):
        write_dashboard(tmp_path)
