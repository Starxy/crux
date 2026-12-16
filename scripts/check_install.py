"""Exercise the real, cached Skills CLI in throwaway Codex projects."""

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "skills"


def files(directory):
    return {
        p.relative_to(directory): p.read_bytes()
        for p in directory.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    }


def workflow_installs():
    """Check the suite selectors in the entry guide and each workflow."""
    prefix = "npx skills add Starxy/crux "
    parser = argparse.ArgumentParser(allow_abbrev=False, add_help=False)
    parser.add_argument("--agent", choices=["codex"], required=True)
    parser.add_argument("--skill", nargs="+", action="extend", required=True)
    guides = [ROOT / "README.md", *sorted((ROOT / "workflows").glob("*/README.md"))]
    for guide in guides:
        text = guide.read_text(encoding="utf-8")
        examples = [line for line in text.splitlines() if line.startswith(prefix)]
        if len(examples) != 1:
            raise SystemExit(f"{guide}: include one command for the Co-Scientist suite")
        # Only extract skill selectors. Never execute Markdown as a shell command.
        args = parser.parse_args(shlex.split(examples[0][len(prefix):]))
        if not all(re.fullmatch(r"[a-z0-9*][a-z0-9*-]*", name) for name in args.skill):
            raise SystemExit(f"{guide}: expected skill names or wildcard selectors")
        yield guide.relative_to(ROOT), tuple(args.skill)


def check_install(npx, project, selectors, expected):
    project.mkdir(parents=True)
    subprocess.run(
        [npx, "--offline", "--yes=false", "--", "skills", "add", str(ROOT),
         "--agent", "codex", "--skill", *selectors, "--no-config", "-y", "--quiet"],
        cwd=project, check=True,
        env={**os.environ, "DISABLE_TELEMETRY": "1", "CI": "true"},
    )
    installed = project / ".agents" / "skills"
    actual = {p.name for p in installed.iterdir() if p.is_dir()}
    label = project.parent.name + "/" + project.name if project.name != "catalog" else "catalog"
    if actual != expected:
        raise SystemExit(f"{label}: missing {expected - actual}, extra {actual - expected}")
    for name in sorted(expected):
        source = files(CATALOG / name)
        target = files(installed / name)
        if source != target:
            changed = [str(p) for p in source.keys() | target.keys() if source.get(p) != target.get(p)]
            raise SystemExit(f"{name}: install differs for {sorted(changed)}")
    runtime = installed / "co-scientist/scripts/runtime.py"
    response = subprocess.run(
        [sys.executable, "-I", "-S", "-B", str(runtime), "doctor"],
        cwd=project, check=True, capture_output=True, encoding="utf-8",
    )
    check = json.loads(response.stdout)
    if len(check["installed"]) != 7 or check["calculators"] != "verified" or check["model_calls"]:
        raise SystemExit(f"{label}: incomplete Co-Scientist installation")
    print(f"Verified {label}: {len(actual)}", flush=True)


def main():
    npx = shutil.which("npx")
    if not npx:
        raise SystemExit("npx is required. See docs/install.md.")
    names = {p.parent.name for p in CATALOG.glob("*/SKILL.md")}
    bundle = {name for name in names if name == "co-scientist" or name.startswith("co-scientist-")}
    commands = {}
    for guide, selectors in workflow_installs():
        commands.setdefault(selectors, []).append(guide)
    with tempfile.TemporaryDirectory(prefix="Crux 安装 ") as tmp:
        base = Path(tmp)
        check_install(npx, base / "catalog", ["*"], names)
        for index, (selectors, guides) in enumerate(commands.items(), 1):
            print("Install instructions:", ", ".join(map(str, guides)), flush=True)
            check_install(npx, base / "suite" / str(index), selectors, bundle)


if __name__ == "__main__":
    main()
