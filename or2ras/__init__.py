"""or2ras: convert OpenRocket (.ork) designs into RASAero II (.CDX1) files, explaining every compromise."""

from .convert import ConversionResult, convert_file, convert_tree
from .decisions import Decision, Resolver
from .issues import Issue

__all__ = [
    "ConversionResult",
    "Decision",
    "Issue",
    "Resolver",
    "convert_file",
    "convert_tree",
]
__version__ = "0.1.0"
