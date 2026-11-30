from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from common.grid import cell_id, inspire_code


def test_build_1km_sums_200m_cells_and_keeps_eurostat_metrics(
    tmp_path: Path,
) -> None:
    from landgrid.origins.outputs import build_origins_1km

    output = tmp_path / "interim"
    output.mkdir()
    eurostat_path = tmp_path / "eurostat.parquet"
    config = yaml.safe_load(
        Path("config/origins.yaml").read_text(encoding="utf-8")
    )
    config["report"]["interim_directory"] = str(tmp_path)
    config["report"]["output_directory"] = str(output)
    config["validation"]["eurostat_grid"] = str(eurostat_path)
    config_path = tmp_path / "origins.yaml"
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

    origins_path = output / config["downscale"][
        "composition_output_pattern"
    ].format(year=2021)
    origin_rows = []
    ff_rows = []
    parent_cells = ((2_400_000, 4_000_000), (2_400_000, 4_001_000))
    for parent_index, (northing, easting) in enumerate(parent_cells):
        for north_offset in range(0, 1000, 200):
            for east_offset in range(0, 1000, 200):
                child_id = cell_id(
                    northing + north_offset, easting + east_offset, 200
                )
                counts = {
                    source: 1.0
                    for source in config["output_fields"]["count_mapping"]
                }
                counts["ind"] = 1.0 if parent_index == 0 else 0.0
                counts["men"] = 2.0 if parent_index == 0 else 0.0
                counts["ind_inc"] = 0.25
                counts["ind_snv"] = 3.0 if parent_index == 0 else 0.0
                origin_rows.append({
                    "cell_id": child_id,
                    "natural_cell_id": "synthetic",
                    "natural_cell_size_m": 1000,
                    **counts,
                })
                ff_rows.append({
                    "cell_id": child_id,
                    "dwellings": 2,
                    "main_residences": 1,
                    "second_homes": 0,
                    "vacant": 1,
                    "houses": 1,
                    "flats": 1,
                })
    pq.write_table(pa.Table.from_pylist(origin_rows), origins_path)
    for vintage, dwellings in ((2022, 2), (2024, 3)):
        vintage_rows = [
            {**row, "dwellings": dwellings}
            for row in ff_rows
        ]
        ff_path = output / config["report"]["ff_cells_pattern"].format(
            vintage=vintage
        )
        pq.write_table(pa.Table.from_pylist(vintage_rows), ff_path)
    pq.write_table(
        pa.Table.from_pylist([
            {
                "GRD_ID": inspire_code(*parent_cells[0], 1000),
                "T": 100,
                "CHG_IN": 7,
                "CHG_OUT": 2,
            },
            {
                "GRD_ID": inspire_code(*parent_cells[1], 1000),
                "T": -1,
                "CHG_IN": None,
                "CHG_OUT": -9999,
            },
        ]),
        eurostat_path,
    )

    result = build_origins_1km(config_path=config_path, year=2021)
    actual = pq.read_table(result["output"]).to_pylist()
    by_cell = {row["cell_id"]: row for row in actual}

    for northing, easting in parent_cells:
        child_ids = {
            cell_id(northing + n, easting + e, 200)
            for n in range(0, 1000, 200)
            for e in range(0, 1000, 200)
        }
        source_rows = [row for row in origin_rows if row["cell_id"] in child_ids]
        parent_id = cell_id(northing, easting, 1000)
        for source, target in config["output_fields"]["count_mapping"].items():
            assert by_cell[parent_id][target] == pytest.approx(
                sum(row[source] for row in source_rows)
            )
        assert by_cell[parent_id]["dwellings"] == 50
        assert by_cell[parent_id]["dwellings_main"] == 25
        assert by_cell[parent_id]["dwellings_second"] == 0
        assert by_cell[parent_id]["dwellings_vacant"] == 25
        assert by_cell[parent_id]["dwellings_house"] == 25
        assert by_cell[parent_id]["dwellings_flat"] == 25
        assert "active" not in by_cell[parent_id]
        assert "cars_0" not in by_cell[parent_id]
        assert "cars_1" not in by_cell[parent_id]
        assert "cars_2p" not in by_cell[parent_id]
        assert "imputed" not in by_cell[parent_id]
        assert "natural_cell_id" not in by_cell[parent_id]

    first = by_cell[cell_id(*parent_cells[0], 1000)]
    assert first["household_size"] == pytest.approx(0.5)
    assert first["income_snv_mean"] == pytest.approx(3)
    assert first["residential_change"] == 9
    assert first["residential_change_abroad"] == 2
    assert first["eurostat_population"] == 100
    second = by_cell[cell_id(*parent_cells[1], 1000)]
    assert second["residential_change"] is None
    assert second["residential_change_abroad"] is None
    assert second["eurostat_population"] is None
    assert second["household_size"] is None
    assert second["income_snv_mean"] is None
    assert result["eurostat_cells_with_any_missing_value"] == 1
    assert result["eurostat_missing_cells"] == {
        "eurostat_population": 1,
        "residential_change": 1,
        "residential_change_abroad": 1,
    }

    temporal_origins = output / config["downscale"]["output_pattern"].format(
        year=2023
    )
    pq.write_table(pa.Table.from_pylist(origin_rows), temporal_origins)
    temporal_result = build_origins_1km(config_path=config_path, year=2023)
    temporal_rows = pq.read_table(temporal_result["output"]).to_pylist()
    assert temporal_rows[0]["dwellings"] == 75
    assert "residential_change" not in temporal_rows[0]
    assert "residential_change_abroad" not in temporal_rows[0]
    assert "eurostat_population" not in temporal_rows[0]
    assert "eurostat_missing_cells" not in temporal_result
