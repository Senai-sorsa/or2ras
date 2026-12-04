"""python -m or2ras.ui [rocket.ork]: the version 1 window (python -m or2ras opens version 2)."""
import sys

from . import run

sys.exit(run(sys.argv[1] if len(sys.argv) > 1 else None))
