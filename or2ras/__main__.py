"""python -m or2ras [rocket.ork]: the window. The typed command line is python -m or2ras.type."""
import sys

args = sys.argv[1:]
if args in (["-h"], ["--help"]):
    print("python -m or2ras [rocket.ork]      open the window (optionally with this rocket)\n"
          "python -m or2ras.type rocket.ork   the same conversion as typed questions; see its --help")
    sys.exit(0)
if len(args) > 1 or (args and args[0].startswith("-")):  # typed options belong to the command line
    print("or2ras: the window takes only a .ork; for options use: python -m or2ras.type " + " ".join(args),
          file=sys.stderr)
    sys.exit(2)

from .ui2 import run  # noqa: E402

sys.exit(run(args[0] if args else None))
