"""python -m or2ras.type rocket.ork [-o out.CDX1 | -o folder] [-y] [--no-log] [--force]: the typed command line
(see or2ras.cli). The window is python -m or2ras."""
import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
