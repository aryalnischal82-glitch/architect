"""
The Architect — CLI entry point.

Accepts a structured payload from the upstream application (YAML or JSON),
builds an infrastructure graph, and emits outputs for the downstream
Terraform generator.

Usage:
    python -m architect.main payload.yaml --output ./output
    python -m architect.main payload.json --output ./output
"""

import json
import sys
from pathlib import Path

try:
    import yaml
    _HAS_YAML = True
except ImportError:
    _HAS_YAML = False

try:
    from rich.console import Console
    console = Console()
    def _print(msg: str) -> None:
        console.print(msg)
except ImportError:
    def _print(msg: str) -> None:
        import re
        print(re.sub(r"\[/?[a-z_ ]+\]", "", msg))

from .schema import UpstreamPayload
from .graph.builder import build
from .output import dot_writer, json_writer, report_writer, svg_renderer, html_writer


def run(payload_path: Path, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)

    # ── Load payload ───────────────────────────────────────────────
    raw = payload_path.read_text()
    if payload_path.suffix in (".yaml", ".yml") and _HAS_YAML:
        data = yaml.safe_load(raw)
    else:
        data = json.loads(raw)

    payload = UpstreamPayload.model_validate(data)

    _print(f"[bold cyan]The Architect[/bold cyan] — processing [bold]{payload.service}[/bold]")
    _print(f"  Environment  : {payload.aws.environment.value}")
    _print(f"  Compute      : {payload.compute.target.value} / {payload.compute.runtime}")
    _print(f"  Dependencies : {len(payload.dependencies)}")
    _print(f"  Compliance   : {[c.value for c in payload.compliance] or 'none'}")

    # ── Build graph ────────────────────────────────────────────────
    graph = build(payload)

    _print(f"\n[bold green]Graph[/bold green] : {len(graph.nodes)} nodes, {len(graph.edges)} edges")

    # ── Emit outputs ───────────────────────────────────────────────
    dot_path    = output_dir / "architecture.dot"
    json_path   = output_dir / "architecture.json"
    iam_path    = output_dir / "iam_policy.json"
    warn_path   = output_dir / "warnings.json"
    report_path = output_dir / "report.md"
    html_path   = output_dir / "report.html"
    svg_path    = output_dir / "architecture.svg"

    dot_writer.write(graph, dot_path)
    digest = json_writer.write(graph, json_path)
    json_writer.write_iam(graph, iam_path)
    report_writer.write(graph, report_path)
    html_writer.write(graph, html_path)
    svg_ok = svg_renderer.render(dot_path, svg_path)

    warn_path.write_text(json.dumps({"warnings": graph.warnings}, indent=2))

    _print(f"\n[bold]Outputs[/bold]")
    _print(f"  {dot_path}     ← Terraform generator reads this")
    _print(f"  {json_path}")
    _print(f"  {iam_path}")
    _print(f"  {report_path}    ← Developer review (Markdown)")
    _print(f"  {html_path}   ← Client report (open in browser)")
    _print(f"  {warn_path}")
    if svg_ok:
        _print(f"  {svg_path}")

    _print(f"\n  Graph SHA256 : {digest}")

    if graph.warnings:
        _print(f"\n[bold red]Warnings ({len(graph.warnings)})[/bold red]")
        for w in graph.warnings:
            _print(f"  ⚠  {w}")


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python -m architect.main <payload.yaml|payload.json> [output_dir]")
        sys.exit(1)
    payload_path = Path(sys.argv[1])
    output_dir   = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("./architect-output")
    run(payload_path, output_dir)


if __name__ == "__main__":
    main()
