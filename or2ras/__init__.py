"""or2ras: convert OpenRocket (.ork) designs into RASAero II (.CDX1) files, explaining every compromise
(and back: .CDX1 -> .ork)."""

from .convert import ConversionResult, convert_file, convert_tree
from .decisions import Decision, Resolver
from .issues import Issue
from .ras2or import convert_cdx1_file, convert_design

__all__ = ["ConversionResult", "Decision", "Issue", "Resolver", "convert_cdx1_file", "convert_design", "convert_file", "convert_tree"]
__version__ = "0.1.0"
