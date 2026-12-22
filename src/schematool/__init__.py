"""schematool: describe a circuit, get a KiCad schematic."""

from .board import Board, DesignError
from .parts import PartsDB
from .symbols import SymbolLibrary
from .yamlspec import load_board

__all__ = ["Board", "DesignError", "PartsDB", "SymbolLibrary", "load_board"]
__version__ = "0.1.0"
