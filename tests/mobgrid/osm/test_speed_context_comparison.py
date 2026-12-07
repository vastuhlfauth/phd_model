import numpy as np
import pytest
from mobgrid.osm.speed_context_comparison import (
    _connected_cell_areas,
    _fit_threshold,
)


@pytest.mark.parametrize(
    "cell_ids",
    [
        [100_001, 100_002],
        [100_001, 200_002],
    ],
)
def test_touching_built_up_cells_form_one_area(cell_ids):
    cells, areas = _connected_cell_areas(np.asarray(cell_ids), 200)

    assert cells.tolist() == sorted(cell_ids)
    assert areas.tolist() == pytest.approx([0.08, 0.08])


def test_threshold_fit_maximizes_length_weighted_tag_agreement():
    threshold, agreement = _fit_threshold(
        values=np.asarray([0.0, 1.0, 2.0, 3.0]),
        urban_labels=np.asarray([False, True, False, True]),
        length_weights=np.asarray([100.0, 1.0, 100.0, 1.0]),
    )

    assert threshold == 3.0
    assert agreement == pytest.approx(201 / 202)
