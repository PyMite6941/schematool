"""Run schematool from inside the npm package, with its bundled PyYAML."""
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here.parent / "src"), str(here / "vendor")]

from schematool.cli import main  # noqa: E402

raise SystemExit(main())
