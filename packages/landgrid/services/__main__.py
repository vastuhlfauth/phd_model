"""Build the BPE service tables for a configured state."""

import argparse
from pathlib import Path

from landgrid.services.bpe import run


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    run(args.root, args.year)


if __name__ == "__main__":
    main()
