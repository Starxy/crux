"""Exercise the real, cached Skills CLI in throwaway Codex projects."""

import argparse
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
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
    """Use the documented selectors, with linked SKILL.md files as the expected set."""
    prefix = "npx skills add Starxy/crux "
    parser = argparse.ArgumentParser(allow_abbrev=False, add_help=False)
    parser.add_argument("--agent", choices=["codex"], required=True)
    parser.add_argument("--skill", nargs="+", action="extend", required=True)
    for guide in sorted((ROOT / "workflows").glob("*/README.md")):
        text = guide.read_text(encoding="utf-8")
        expected = set(re.findall(r"\]\(\.\./\.\./skills/([a-z0-9-]+)/SKILL\.md\)", text))
        examples = [line for line in text.splitlines() if line.startswith(prefix)]
        if not expected or len(examples) != 1:
            raise SystemExit(f"{guide}: include skill links and one Codex install command")
        # Only extract skill selectors. Never execute Markdown as a shell command.
        args = parser.parse_args(shlex.split(examples[0][len(prefix):]))
        if not all(re.fullmatch(r"[a-z0-9*][a-z0-9*-]*", name) for name in args.skill):
            raise SystemExit(f"{guide}: expected skill names or wildcard selectors")
        yield guide.parent.name, args.skill, expected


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
    print(f"Verified {label}: {len(actual)}", flush=True)


def main():
    npx = shutil.which("npx")
    if not npx:
        raise SystemExit("npx is required. See docs/install.md.")
    names = {p.parent.name for p in CATALOG.glob("*/SKILL.md")}
    if not names:
        raise SystemExit("No skills found in skills/")
    with tempfile.TemporaryDirectory(prefix="Crux 安装 ") as tmp:
        base = Path(tmp)
        check_install(npx, base / "catalog", ["*"], names)
        for workflow, selectors, expected in workflow_installs():
            check_install(npx, base / "workflow" / workflow, selectors, expected)
        for name in sorted(names):
            check_install(npx, base / "single" / name, [name], {name})


if __name__ == "__main__":
    main()
