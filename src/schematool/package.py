"""Bundle a schematic as a KiCad project, and zip it for other tools.

EasyEDA Pro, Autodesk Fusion and Altium Designer all have KiCad importers
that take a KiCad project. ``schematool build --package`` makes one:

    weather-node/
        weather-node.kicad_pro
        weather-node.kicad_sch
    weather-node.zip   (the same folder, zipped, for upload)

The schematic already carries a copy of every symbol it uses, so the
project needs no extra library files.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from .board import Board


def project_file(name: str) -> dict:
    """The smallest .kicad_pro that KiCad accepts. KiCad fills in the rest on save."""
    return {"meta": {"filename": f"{name}.kicad_pro", "version": 1}}


def write_package(board: Board, folder: Path):
    """Write <folder>/<name>.kicad_pro and .kicad_sch, plus <folder>.zip next to it."""
    name = folder.name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.kicad_pro").write_text(json.dumps(project_file(name), indent=2) + "\n",
                                              encoding="utf-8")
    result = board.write(folder / f"{name}.kicad_sch")
    zip_path = folder.with_suffix(".zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(folder.iterdir()):
            if f.is_file():
                z.write(f, f"{name}/{f.name}")
    return result, zip_path
