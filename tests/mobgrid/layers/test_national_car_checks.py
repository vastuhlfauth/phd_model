import subprocess
import sys

import numpy as np
import pyarrow as pa
from mobgrid.graph.csr import csr_from_indexed_edges
from mobgrid.layers.national_car_checks import (
    compare_pairs,
    component_membership,
    sample_pairs,
)


def _graph(sources, targets, times):
    return csr_from_indexed_edges(
        "combined_car",
        np.arange(4, dtype=np.int64),
        np.array(sources),
        np.array(targets),
        {"time_s": np.array(times, dtype=np.float32)},
        reference_mass_kg=74,
        bike_mass_kg=0,
    )


def _nodes():
    return pa.table({
        "index": pa.array([0, 1, 2, 3], type=pa.int64()),
        "kind": ["cell", "cell", "cell", "cell"],
        "cell_id": pa.array([11, 12, 13, 14], type=pa.int64()),
    })


def test_components_preserve_isolated_and_directed_nodes():
    graph = _graph([0, 1, 2], [1, 0, 1], [1, 1, 1])
    members = component_membership(graph, _nodes()).to_pydict()
    components = members["component"]
    assert components[0] == components[1]
    assert len({components[0], components[2], components[3]}) == 3
    assert members["component_size"][0] == 2


def test_pair_comparison_flags_slower_and_missing_paths():
    pilot = _graph([0, 0, 0], [1, 2, 3], [10, 10, 10])
    national = _graph([0, 0], [1, 2], [9, 11])
    pairs = pa.table({
        "origin_cell": [11, 11, 11, 12], "destination_cell": [12, 13, 14, 11]
    })
    result = compare_pairs(pilot, _nodes(), national, _nodes(), pairs).to_pydict()
    assert result["pilot_time_s"] == [10, 10, 10, None]
    assert result["national_time_s"] == [9, 11, None, None]
    assert result["status"] == ["ok", "slower", "unreachable", "pilot_unreachable"]


def test_sample_pairs_are_reproducible_unique_and_restricted_to_shared_cells():
    pilot = _nodes()
    candidate = _nodes().slice(1)
    pairs = sample_pairs(pilot, candidate, origins=2, destinations=3).to_pydict()
    assert pairs["origin_cell"] == [12, 12, 12, 14, 14, 14]
    assert pairs["destination_cell"] == [12, 13, 14, 12, 13, 14]


def test_sample_pairs_runs_in_fresh_process():
    code = (
        "import pyarrow as pa; "
        "from mobgrid.layers.national_car_checks import sample_pairs; "
        "n=pa.table({'kind':['cell'],'cell_id':pa.array([1],type=pa.int64())}); "
        "assert len(sample_pairs(n,n,origins=1,destinations=1)) == 1"
    )
    subprocess.run([sys.executable, "-c", code], check=True)
