from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.osm import radar_speeds
from mobgrid.osm.config import load_network_config
from mobgrid.osm.costs import _save_checkpoint
from mobgrid.osm.radar_speeds import (
    _PREVIOUS_MATCHING_SHA256,
    _matching_checkpoint_matches_fit_only,
    _matching_logic_sha256,
)

ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize(
    "stored_logic",
    [
        _PREVIOUS_MATCHING_SHA256,
        "01e5e0b37dff2d26e3ee20abab179ade512afcb2f410d87a945257efd1469b3b",
    ],
)
def test_fit_only_reuses_match_cache_after_context_only_input_changes(
    tmp_path, stored_logic
):
    """Section 8.1: context refresh must preserve validated point assignments."""
    output = tmp_path / "matched.parquet"
    checkpoint = output.with_suffix(".json")
    pq.write_table(
        pa.table(
            {
                "year": [2021],
                "mesure": [50],
                "limite": [50],
                "segment": [0],
                "moved_from_highway": [None],
            }
        ),
        output,
    )
    match_settings = {
        "peak_periods": [["07:00", "09:30"]],
        "match_distance_m": 20,
        "match_preference_classes": ["residential"],
        "match_preferred_classes": ["primary"],
    }
    old_signature = {
        "logic_sha256": stored_logic,
        "edges": {"path": "edges", "size": 1, "mtime_ns": 1},
        "boundary": {"path": "boundary", "size": 1, "mtime_ns": 1},
        "csv": {"path": "radar.csv", "size": 1, "mtime_ns": 1},
        "costs": {"path": "costs", "size": 1, "mtime_ns": 1},
        "radar_config": {**match_settings, "context_rule": "road_density"},
    }
    _save_checkpoint(checkpoint, old_signature, output)
    current_signature = {
        **old_signature,
        "logic_sha256": "current-logic",
        "costs": {"path": "costs", "size": 2, "mtime_ns": 2},
        "car_config": {"context_rule": "intersection_density"},
        "radar_config": {**match_settings, "context_rule": "intersection_density"},
    }

    assert _matching_checkpoint_matches_fit_only(
        checkpoint, output, current_signature
    )
    changed_settings = {
        **current_signature,
        "radar_config": {**current_signature["radar_config"], "match_distance_m": 30},
    }
    assert not _matching_checkpoint_matches_fit_only(
        checkpoint, output, changed_settings
    )
    for key in ("edges", "boundary", "csv"):
        assert not _matching_checkpoint_matches_fit_only(
            checkpoint, output, {**current_signature, key: {"changed": True}}
        )
    _save_checkpoint(checkpoint, current_signature, output)
    assert _matching_checkpoint_matches_fit_only(
        checkpoint, output, current_signature
    )
    assert not _matching_checkpoint_matches_fit_only(
        checkpoint, output, {**current_signature, "logic_sha256": "changed-matching"}
    )


def test_fit_only_rejects_missing_checkpoint(tmp_path):
    assert not _matching_checkpoint_matches_fit_only(
        tmp_path / "missing.json", tmp_path / "missing.parquet", {}
    )


def test_matching_fingerprint_ignores_reports_but_detects_matching_changes(monkeypatch):
    digest = _matching_logic_sha256()

    def replacement(*_args, **_kwargs):
        raise AssertionError("not executed")

    monkeypatch.setattr(radar_speeds, "write_report", replacement)
    assert _matching_logic_sha256() == digest
    monkeypatch.setattr(radar_speeds, "match_points", replacement)
    assert _matching_logic_sha256() != digest


def _write_unfitted_checkpoint(tmp_path, network):
    from mobgrid.osm.costs import (
        _CAR_BUILD_VERSION,
        _file_signature,
        _unfitted_car_config,
    )

    edges = tmp_path / "edges.parquet"
    costs = tmp_path / "unfitted" / "car_costs.parquet"
    checkpoint = costs.parent / "car.json"
    edges.parent.mkdir(parents=True, exist_ok=True)
    costs.parent.mkdir(parents=True, exist_ok=True)
    edges.write_bytes(b"current edges")
    costs.write_bytes(b"unfitted costs")
    unfitted = _unfitted_car_config(network)
    signature = {
        "version": _CAR_BUILD_VERSION,
        "edges": _file_signature(edges),
        "config": unfitted.car_speed.model_dump(mode="json"),
    }
    _save_checkpoint(checkpoint, signature, costs)
    return edges, costs, checkpoint


def test_radar_matching_accepts_fresh_unfitted_baseline(tmp_path):
    network = load_network_config(ROOT / "config" / "network.yaml")
    edges, costs, checkpoint = _write_unfitted_checkpoint(tmp_path, network)

    assert radar_speeds._validate_unfitted_baseline_costs(
        edges, costs, checkpoint, network
    ) == costs


def test_radar_matching_rejects_stale_unfitted_baseline(tmp_path):
    network = load_network_config(ROOT / "config" / "network.yaml")
    edges, costs, checkpoint = _write_unfitted_checkpoint(tmp_path, network)
    edges.write_bytes(b"changed edges")

    with pytest.raises(ValueError, match="unfitted baseline.*stale"):
        radar_speeds._validate_unfitted_baseline_costs(
            edges, costs, checkpoint, network
        )
