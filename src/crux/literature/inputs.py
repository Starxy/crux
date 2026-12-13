"""Import a verified audit. Send summaries only, keep excerpt provenance locally."""

from pathlib import Path

from ..files import load_inputs, parse_json
from ..models import Inputs
from .cli import read, render
from .gaps import brief


def research_inputs(goal: Path, project: str, evidence: Path | None, context: Path | None,
                    expected: str | None, gap: str | None = None):
    if not evidence or not evidence.is_dir():
        if expected or gap:
            raise ValueError("--evidence-sha256 and --gap require a literature audit directory")
        return load_inputs(goal, project, evidence, context), None
    packet, summary, identity = read(evidence, expected)
    if not packet.checks:
        raise ValueError("expected literature audit, not search or collection")
    files, _ = render(packet)
    base = load_inputs(goal, project, None, context)
    inputs = Inputs(question=base.question, evidence=parse_json(files["evidence.json"].decode()))
    provenance = parse_json(files["audit.json"].decode())
    provenance.update(manifest_sha256=identity, search_status=summary["status"])
    if gap is not None:
        if "gaps.json" not in files:
            raise ValueError("use the output of literature gaps with --gap")
        analysis = parse_json(files["gaps.json"].decode())
        if gap not in analysis["questions"]:
            raise ValueError("unknown gap ID")
        row = analysis["questions"][gap]
        provenance.update(gap=row, coverage=analysis["coverage"])
        inputs.question.scope.append(brief(row, analysis["coverage"]))
    return inputs, provenance
