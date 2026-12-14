import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.od.store import (
    RawTileWriter,
    checkpoint_matches,
    curve_schema,
    energy_unit_for,
    finalize_run,
    quantize_uint16,
    raw_nearest_schema,
    raw_od_schema,
    write_checkpoint,
)


def test_energy_unit_keeps_tenths_until_uint16_would_overflow():
    assert energy_unit_for(6553.5) == 0.1
    assert energy_unit_for(6553.6) == 1.0


def test_uint16_conversion_checks_bounds_before_cast():
    np.testing.assert_array_equal(
        quantize_uint16(np.array([0.0, 6553.5]), 0.1), [0, 65535]
    )
    with pytest.raises(OverflowError, match="uint16"):
        quantize_uint16(np.array([6553.6]), 0.1)


def test_tile_checkpoint_requires_all_atomically_written_products(tmp_path):
    directory = tmp_path / "tile=N0E0"
    outputs = tuple(
        directory / name
        for name in (
            "od_raw.parquet",
            "curves_raw.parquet",
            "nearest_raw.parquet",
        )
    )
    marker = tmp_path / "checkpoints" / "tile.json"
    directory.mkdir()
    outputs[0].write_bytes(b"partial")
    assert not checkpoint_matches(marker, "fingerprint", outputs)

    writer = RawTileWriter(directory, "car")
    writer.append(
        pa.Table.from_pylist([], schema=raw_od_schema("car")),
        pa.Table.from_pylist([], schema=curve_schema(raw=True)),
        pa.Table.from_pylist([], schema=raw_nearest_schema()),
    )
    completed = writer.commit()
    write_checkpoint(marker, "fingerprint", completed)

    assert checkpoint_matches(marker, "fingerprint", completed)
    completed[1].write_bytes(b"changed")
    assert not checkpoint_matches(marker, "fingerprint", completed)


def test_finalize_uses_one_energy_unit_across_tile_products(tmp_path):
    raw_directory = tmp_path / "raw" / "tile=N0E0"
    raw_directory.mkdir(parents=True)
    writer = RawTileWriter(raw_directory, "car")
    writer.append(
        pa.Table.from_pylist(
            [
                {
                    "origin_cell": 10,
                    "destination_cell": 20,
                    "level": 1000,
                    "time_s": 20.0,
                    "distance_m": 40.0,
                    "energy_kj": 6553.6,
                }
            ],
            schema=raw_od_schema("car"),
        ),
        pa.Table.from_pylist(
            [
                {
                    "origin_cell": 10,
                    "metric": "time",
                    "type": "jobs",
                    "bin": 0,
                    "count": 1.0,
                }
            ],
            schema=curve_schema(raw=True),
        ),
        pa.Table.from_pylist(
            [
                {
                    "origin_cell": 10,
                    "type": "Primary school",
                    "rank": 1,
                    "destination_cell": 20,
                    "time_s": 20.0,
                    "distance_m": 40.0,
                    "energy_kj": 6553.7,
                    "count": 1,
                }
            ],
            schema=raw_nearest_schema(),
        ),
    )
    writer.commit()

    with duckdb.connect() as connection:
        finalized = finalize_run(
            connection,
            (("N0E0", raw_directory),),
            tmp_path / "final",
            "car",
        )

    assert finalized.energy_unit_kj == 1.0
    assert finalized.overflow_rows_at_100j == 2
    output = tmp_path / "final" / "tile=N0E0" / "od.parquet"
    table = pq.read_table(output)
    assert table.schema.field("energy_100j").type == pa.uint16()
    assert table.column("energy_100j").to_pylist() == [6554]
    assert pq.read_schema(output).metadata[b"energy_unit_kj"] == b"1"


def test_bike_finalization_records_mass_rescaling_parts(tmp_path):
    raw_directory = tmp_path / "raw" / "tile=N0E0"
    raw_directory.mkdir(parents=True)
    writer = RawTileWriter(raw_directory, "bike")
    writer.append(
        pa.Table.from_pylist(
            [
                {
                    "origin_cell": 10,
                    "destination_cell": 20,
                    "level": 1000,
                    "time_s": 20.0,
                    "distance_m": 40.0,
                    "energy_kj": 10.0,
                    "energy_body_kj": 7.4,
                    "energy_fixed_kj": 2.6,
                }
            ],
            schema=raw_od_schema("bike"),
        ),
        pa.Table.from_pylist([], schema=curve_schema(raw=True)),
        pa.Table.from_pylist([], schema=raw_nearest_schema()),
    )
    writer.commit()

    with duckdb.connect() as connection:
        finalize_run(
            connection,
            (("N0E0", raw_directory),),
            tmp_path / "final",
            "bike",
            energy_metadata={
                "bike_reference_mass_kg": "74",
                "bike_mass_kg": "15",
            },
        )

    output = tmp_path / "final" / "tile=N0E0" / "od.parquet"
    table = pq.read_table(output)
    assert table.column("energy_body_100j").to_pylist() == [74]
    assert table.column("energy_fixed_100j").to_pylist() == [26]
    assert pq.read_schema(output).metadata[b"bike_reference_mass_kg"] == b"74"
