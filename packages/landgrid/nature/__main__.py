"""Build nature polygons and render their pilot report."""

import argparse
from pathlib import Path

from landgrid.nature.pipeline import run_polygons, write_nature_report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    polygons = commands.add_parser("polygons", help="build one state's nature output")
    polygons.add_argument("--year", type=int, required=True)
    polygons.add_argument("--force", action="store_true")
    polygons.add_argument("--root", type=Path, default=Path.cwd())
    polygons.add_argument(
        "--national-dir", type=Path,
        help="clip features from this national partitioned pass instead of the PBF",
    )

    report = commands.add_parser("report", help="write the two-state nature report")
    report.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()

    if args.command == "polygons":
        run_polygons(
            args.root, args.year, force=args.force, national_dir=args.national_dir
        )
        return
    try:
        destination = write_nature_report(args.root)
    except (FileNotFoundError, ValueError) as error:
        parser.error(str(error))
    print(f"Wrote {destination}")


if __name__ == "__main__":
    main()
