from pathlib import Path

import pytest
from mobgrid.osm.config import (
    AvatarConfig,
    RadarSpeedConfig,
    load_network_config,
)
from pydantic import ValidationError

ROOT = Path(__file__).parents[3]


@pytest.mark.parametrize("department", ["2A", "2B"])
def test_network_department_configs_accept_corsica(department: str) -> None:
    network = load_network_config(ROOT / "config" / "network.yaml")
    assert network.avatar is not None
    radar = RadarSpeedConfig.model_validate({
        **network.radar_speeds.model_dump(),
        "department": department,
    })
    avatar = AvatarConfig.model_validate({
        **network.avatar.model_dump(),
        "department": department,
    })
    assert radar.department == avatar.department == department


@pytest.mark.parametrize("department", ["00", "96", "2C"])
def test_network_department_configs_reject_invalid_codes(department: str) -> None:
    network = load_network_config(ROOT / "config" / "network.yaml")
    assert network.avatar is not None
    with pytest.raises(ValidationError):
        RadarSpeedConfig.model_validate({
            **network.radar_speeds.model_dump(),
            "department": department,
        })
    with pytest.raises(ValidationError):
        AvatarConfig.model_validate({
            **network.avatar.model_dump(),
            "department": department,
        })
