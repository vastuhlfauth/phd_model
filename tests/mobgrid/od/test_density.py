import numpy as np
from mobgrid.energy.rates import load_energy_config
from mobgrid.od.density import classify_density


def test_density_classes_use_configured_activity_thresholds():
    thresholds = load_energy_config("config/energy.yaml").density_class_thresholds
    activity = np.array(
        [
            0.0,
            49.999,
            50.0,
            434.999,
            435.0,
            2199.999,
            2200.0,
        ]
    )

    classes = classify_density(np.log1p(activity), thresholds)

    assert classes.tolist() == [
        "very_sparse",
        "very_sparse",
        "sparse",
        "sparse",
        "intermediate",
        "intermediate",
        "dense",
    ]
