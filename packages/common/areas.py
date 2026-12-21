"""Areas for the national runner (one département core plus a halo).

Mechanism: one working folder per area (``data/areas/dXX``) with its own
``config/`` copy and a generated ``config/pilot.yaml``. Every landgrid stage
already reads ``root/config`` and writes under ``root/data``, so no stage needs
to know about areas. ``pilot`` is the repository root itself (département 33,
50 km) and is never modified.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

PILOT_AREA = "pilot"
PILOT_DEPARTMENT = "33"
DEFAULT_HALO_KM = 50.0
AREAS_DIR = Path("data") / "areas"
# Choice files made once on the pilot and reused by every area.
SEED_FILES = (
    "data/interim/landgrid/composition_method_choice_2021.json",
    "data/interim/landgrid/jobs_market_key_choice.json",
    "docs/data/bpe/counts_by_code.csv",
)
_CONFIG_SUFFIXES = {".yaml", ".csv"}


def metropolitan_departments() -> tuple[str, ...]:
    """Return the 96 metropolitan département codes, with 2A and 2B."""
    codes = [f"{number:02d}" for number in range(1, 96) if number != 20]
    codes[18:18] = ["2A", "2B"]
    return tuple(codes)


@dataclass(frozen=True)
class AreaSpec:
    """One area: a core département and a halo width in kilometres."""

    name: str
    department: str
    halo_km: float

    @property
    def is_pilot(self) -> bool:
        """Whether the area is the repository-root pilot."""
        return self.name == PILOT_AREA


def area_name(department: str) -> str:
    """Return the folder name of a département, for example ``d2A``."""
    return f"d{department}"


def resolve_area(
    name: str, repo_root: Path | None = None, halo_km: float | None = None
) -> AreaSpec:
    """Resolve ``pilot`` or ``dXX``; the halo defaults to ``config/areas.yaml``."""
    if name == PILOT_AREA:
        return AreaSpec(PILOT_AREA, PILOT_DEPARTMENT, halo_km or DEFAULT_HALO_KM)
    code = name[1:] if name.startswith("d") else name
    code = code.upper()
    if code not in metropolitan_departments():
        raise ValueError(f"unknown metropolitan département: {name!r}")
    return AreaSpec(area_name(code), code, halo_km or _configured_halo(repo_root, code))


def _configured_halo(repo_root: Path | None, department: str) -> float:
    path = (repo_root or Path.cwd()) / "config" / "areas.yaml"
    if not path.exists():
        return DEFAULT_HALO_KM
    settings = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    overrides = settings.get("halo_km_by_department") or {}
    return float(overrides.get(department, settings.get("halo_km", DEFAULT_HALO_KM)))


class NetworkAreaSettings(BaseModel):
    """Network-stage halo in kilometres, independent of the road clip."""

    model_config = ConfigDict(extra="ignore")
    network_halo_km: float = Field(gt=0, allow_inf_nan=False)


def network_halo_km(path: Path, *, clip_halo_km: float) -> float:
    """Load the network margin, which must fit within the road clip (8.1)."""
    settings = NetworkAreaSettings.model_validate(
        yaml.safe_load(path.read_text(encoding="utf-8"))
    )
    if settings.network_halo_km > clip_halo_km:
        raise ValueError("network halo must not exceed the road-clip halo")
    return settings.network_halo_km


def area_root(spec: AreaSpec, repo_root: Path) -> Path:
    """Return the working folder of an area (the repo root for the pilot)."""
    return repo_root if spec.is_pilot else repo_root / AREAS_DIR / spec.name


def _link_directory(link: Path, target: Path) -> None:
    if link.exists() or link.is_symlink():
        return
    link.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            check=True,
            capture_output=True,
        )
    else:
        os.symlink(target, link, target_is_directory=True)


def prepare_area(spec: AreaSpec, repo_root: Path) -> Path:
    """Create or refresh the working folder of an area and return it.

    Config files are recopied on every call, ``config/pilot.yaml`` is generated
    from the area, ``data/raw`` links to the shared raw data, and the pilot's
    choice files are seeded once.
    """
    root = area_root(spec, repo_root)
    if spec.is_pilot:
        return root
    config_dir = root / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    for item in (repo_root / "config").iterdir():
        if (
            item.is_file() and item.suffix in _CONFIG_SUFFIXES
            and item.name != "pilot.yaml"
        ):
            shutil.copy2(item, config_dir / item.name)
    pilot = yaml.safe_load((repo_root / "config" / "pilot.yaml").read_text("utf-8"))
    pilot["department"] = spec.department
    pilot["halo_km"] = spec.halo_km
    target_pilot = config_dir / "pilot.yaml"
    content = yaml.safe_dump(pilot, sort_keys=False)
    if (
        not target_pilot.is_file()
        or target_pilot.read_text(encoding="utf-8") != content
    ):
        target_pilot.write_text(content, encoding="utf-8")
    _link_directory(root / "data" / "raw", repo_root / "data" / "raw")
    if (repo_root / "packages").is_dir():
        _link_directory(root / "packages", repo_root / "packages")
    shared = Path("data") / "interim" / "landgrid" / "ff_shared"
    (repo_root / shared).mkdir(parents=True, exist_ok=True)
    _link_directory(root / shared, repo_root / shared)
    contours_shared = Path("data") / "interim" / "landgrid" / "shared"
    (repo_root / contours_shared).mkdir(parents=True, exist_ok=True)
    _link_directory(root / contours_shared, repo_root / contours_shared)
    for relative in SEED_FILES:
        source, target = repo_root / relative, root / relative
        if (relative.endswith("jobs_market_key_choice.json")
                and (repo_root / "config" / "jobs.yaml").is_file()):
            jobs = yaml.safe_load(
                (repo_root / "config" / "jobs.yaml").read_text(encoding="utf-8")
            )
            if isinstance(jobs, dict) and "report" in jobs:
                national_choice = (
                    repo_root / jobs["report"]["national_directory"]
                    / jobs["market"]["choice_file"]
                )
                if national_choice.is_file():
                    source = national_choice
        if not source.exists():
            continue
        if relative.endswith("jobs_market_key_choice.json"):
            payload = json.loads(source.read_text(encoding="utf-8"))
            if payload.get("national_fit_version") == 1:
                target.parent.mkdir(parents=True, exist_ok=True)
                content = json.dumps(payload, indent=2, sort_keys=True) + "\n"
                if not target.is_file() or target.read_text("utf-8") != content:
                    target.write_text(content, encoding="utf-8")
                continue
            if payload.get("scope") == "national_core_communes":
                area_scores = payload.get("area_score_files", {}).get(spec.name)
                if not isinstance(area_scores, dict):
                    raise ValueError(
                        f"national jobs choice has no score provenance for {spec.name}"
                    )
                payload["score_sha256"] = area_scores.get("market", {})
                payload["public_score_sha256"] = area_scores.get("public", {})
                payload["agriculture_score_sha256"] = area_scores.get(
                    "agriculture", {}
                )
                area_config = payload.get("area_config_signatures", {}).get(
                    spec.name
                )
                if not isinstance(area_config, dict):
                    raise ValueError(
                        f"national jobs choice has no config provenance for {spec.name}"
                    )
                payload["public_config_signatures"] = area_config.get("public", {})
                payload["agriculture_config_signatures"] = area_config.get(
                    "agriculture", {}
                )
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    json.dumps(payload, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8",
                )
                continue
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    return root
