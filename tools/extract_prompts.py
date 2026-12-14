"""Reproduce the published English prompts from the pinned local supplement."""
import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PDF = ROOT / "references/papers/Co-Scientist-Supplementary.pdf"
PIN = "e5595509a10da6e4d24c7df399d0f60e922d628cf1647df3880f8b0ba1c93fbc"
OUT = ROOT / "crux/prompts/paper"
NOTE9 = [
    ("literature", "9.1", "62"),
    ("generation_debate", "9.1", "63-64"),
    ("observation", "9.2", "64-65"),
    ("pairwise", "9.3", "65-66"),
    ("ranking_debate", "9.3", "66-67"),
    ("feasibility", "9.4", "67-68"),
    ("out_of_box", "9.4", "68"),
    ("meta_review", "9.5", "69"),
]
NOTE8 = [
    ("propose", "58"), ("debate", "58"), ("full_review", "58"),
    ("decompose", "58"), ("compare", "59"), ("combine", "59"),
    ("simplify", "60"), ("diverge", "60"), ("feedback", "60"), ("overview", "61"),
]


def normalize(block):
    # Preserve line boundaries and punctuation. Remove layout padding and page breaks.
    lines = [s.rstrip() for s in block.replace("\f", "").splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines).strip()) + "\n"


def extract():
    if hashlib.sha256(PDF.read_bytes()).hexdigest() != PIN:
        raise ValueError("Unexpected supplementary PDF. See references/README.md.")
    raw = subprocess.check_output(
        ["pdftotext", "-layout", "-enc", "UTF-8", "-f", "56", "-l", "69", str(PDF), "-"]
    ).decode().replace("\r\n", "\n")
    pseudo, prompts = raw.split("9 Prompts for the specialized agents in Co-Scientist")
    calls = re.findall(r'CALL LanguageModel with prompt:\s*"(.*?)"', pseudo, re.S)
    for (name, pages), body in zip(NOTE8, calls, strict=True):
        yield "short_" + name, "8", pages, normalize(body)
    # Three kinds of PDF boundaries occur here: a new section, a bullet,
    # or a continuation of the previous prompt on the next page.
    prompts = prompts.replace("\f", "")
    blocks = re.split(r"(?m)^[ \t]*None[ \t]*\n(?= *You are an expert)", prompts)[1:]
    for (name, note, pages), body in zip(NOTE9, blocks, strict=True):
        body = re.split(r"(?m)^\s*(?:●|9\.\d+ Prompt)", body, maxsplit=1)[0]
        yield name, note, pages, normalize(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="regenerate tracked files")
    args = parser.parse_args()
    outputs, manifest = {}, {}
    for name, section, pages, body in extract():
        data = body.encode()
        outputs[name + ".txt"] = data
        manifest[name] = {"note": section, "pages": pages, "sha256": hashlib.sha256(data).hexdigest()}
    outputs["manifest.json"] = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
    if args.write:
        OUT.mkdir(parents=True, exist_ok=True)
        for name, data in outputs.items():
            (OUT / name).write_bytes(data)
    stale = {name for name, data in outputs.items()
             if not (OUT / name).exists() or (OUT / name).read_bytes() != data}
    stale |= {p.name for p in OUT.glob("*.txt")} - outputs.keys()
    if stale:
        raise SystemExit(f"Prompt mismatch: {sorted(stale)}")
    print(f"Verified {len(manifest)} prompts against {PIN}")


if __name__ == "__main__":
    main()
