import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mobgrid.layers.network_margin_check import compare_core_edges
from mobgrid.osm.edges import EDGE_COLUMNS


def test_compare_core_edges_counts_missing_extra_and_changed_fields(tmp_path):
    def write_edges(name, rows):
        table = {
            column: [row.get(column, 0) for row in rows] for column in EDGE_COLUMNS
        }
        path = tmp_path / name
        pq.write_table(pa.table(table), path)
        return path

    previous = write_edges("previous.parquet", [
        {"edge_key": 1, "from_node_id": 1, "length_m": 10},
        {"edge_key": 2, "from_node_id": 1, "length_m": 10},
        {"edge_key": 3, "from_node_id": 2, "length_m": 10},
    ])
    reduced = write_edges("reduced.parquet", [
        {"edge_key": 1, "from_node_id": 1, "length_m": 11},
        {"edge_key": 4, "from_node_id": 1, "length_m": 10},
    ])
    nodes = tmp_path / "nodes.parquet"
    pq.write_table(pa.table({
        "node_id": [1, 2], "x": [1.0, 3.0], "y": [1.0, 3.0]
    }), nodes)
    with duckdb.connect() as connection:
        connection.execute("LOAD spatial")
        connection.execute("""
            CREATE TEMP TABLE department_boundary AS
            SELECT ST_GeomFromText(
                'POLYGON ((0 0, 2 0, 2 2, 0 2, 0 0))'
            ) AS geom
        """)
        result = compare_core_edges(connection, previous, nodes, reduced, nodes)
    assert result == {
        "previous": 2, "reduced": 2, "missing": 1, "extra": 1, "changed": 1
    }
    pq.write_table(pa.table({
        "node_id": [2], "x": [3.0], "y": [3.0]
    }), nodes)
    with duckdb.connect() as connection:
        with pytest.raises(ValueError, match="no start node"):
            compare_core_edges(connection, previous, nodes, reduced, nodes)
