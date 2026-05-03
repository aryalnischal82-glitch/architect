"""Render a .dot file to SVG using the graphviz CLI."""

import subprocess
import shutil
from pathlib import Path


def render(dot_path: Path, svg_path: Path) -> bool:
    if not shutil.which("dot"):
        return False

    result = subprocess.run(
        ["dot", "-Tsvg", str(dot_path), "-o", str(svg_path)],
        capture_output=True,
        text=True,
    )

    return result.returncode == 0
