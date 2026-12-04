import pyarrow as pa
import pyarrow.parquet as pq
from mobgrid.osm.costs import _save_checkpoint
from mobgrid.osm.radar_speeds import (
    _PREVIOUS_MATCHING_SHA256,
    _matching_checkpoint_matches_fit_only,
)


def test_fit_only_reuses_match_cache_after_context_only_input_changes(tmp_path):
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
        "logic_sha256": _PREVIOUS_MATCHING_SHA256,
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
