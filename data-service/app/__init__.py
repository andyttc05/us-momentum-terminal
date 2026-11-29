"""US Momentum Terminal market data service."""

__version__ = "1.0.0"

from pathlib import Path

# Resolve the common calculation modules under this service's package name.
__path__.append(str(Path(__file__).resolve().parents[2] / "strategy"))
