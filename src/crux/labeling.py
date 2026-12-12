"""Interactive review using the two distributable files only."""

import itertools
import re
import unicodedata
from pathlib import Path

from .blind import Labels, PairLabel
from .files import MAX_INPUT, digest, encode, parse_json, read_bytes, read_json
from .storage import artifact_path, atomic_write

CHOICES = {"1": "duplicate", "2": "distinct", "3": "unsure"}


def public_materials(review: Path) -> tuple[Labels, str, dict[str, str]]:
    review = review.resolve()
    template = Labels.model_validate(read_json(artifact_path(review, "labels.json")))
    raw = artifact_path(review, "materials.md").read_bytes()
    if digest(raw) != template.materials_sha256:
        raise ValueError("review materials changed")
    # Candidate content is untrusted. Do not forward terminal control sequences.
    text = "".join(c for c in raw.decode() if c == "\n" or not unicodedata.category(c).startswith("C"))
    sections = re.split(r"^## (C\d{3})$", text, flags=re.MULTILINE)
    cards = dict(zip(sections[1::2], sections[2::2], strict=True))
    if (len(cards) < 2 or 1 + 2 * len(cards) != len(sections)
            or set(template.by_pair(cards)) != set(itertools.combinations(sorted(cards), 2))
            or template.reviewer or any(p.label or p.reason for p in template.pairs)):
        raise ValueError("use the complete blank review template")
    return template, sections[0].strip(), cards


def save_labels(path: Path, answers: Labels, previous: bytes | None) -> bytes:
    body = encode(answers.model_dump())
    if len(body) > MAX_INPUT:
        raise ValueError("labels exceed 1 MiB, shorten reasons before continuing")
    if previous is None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(body)
    else:
        if path.is_symlink() or read_bytes(path) != previous:
            raise ValueError("answer file changed during review")
        atomic_write(path, body)
    return body


def label_pairs(review: Path, output: Path, reviewer: str) -> None:
    template, intro, cards = public_materials(review)
    answers = Labels(packet_sha256=template.packet_sha256, materials_sha256=template.materials_sha256,
                     reviewer=reviewer, pairs=[])
    previous = None
    if output.exists():
        if output.is_symlink():
            raise ValueError("answer file must not be a link")
        previous = read_bytes(output)
        existing = Labels.model_validate(parse_json(previous.decode("utf-8-sig")))
        if existing.model_dump(exclude={"pairs"}) != answers.model_dump(exclude={"pairs"}):
            raise ValueError("answer file belongs to a different reviewer or packet")
        existing.by_pair(cards)
        answers = existing
    saved = answers.by_pair(cards)
    total = len(template.pairs)
    print(intro)
    print(f"\n代号 {answers.reviewer} · 共 {total} 对 · 每完成一对自动保存到 {output}")
    for pair in template.pairs:
        identity = (pair.a, pair.b)
        prior = saved.get(identity)
        if prior and prior.label:
            continue
        print(f"\n待复核　{pair.a} 和 {pair.b}")
        for code in identity:
            print(f"\n{code}\n{cards[code].strip()}")
        try:
            while True:
                choice = input("\n1 实质重复　2 可区分　3 资料不足　回车跳过　q 退出 > ").strip().lower()
                if choice in CHOICES or choice in ("", "q"):
                    break
            if choice == "q":
                break
            if not choice:
                continue
            reason = input("判断依据或可区分的观测（可留空）> ").strip()
        except EOFError:
            break
        item = PairLabel(a=pair.a, b=pair.b, label=CHOICES[choice],
                         reason=reason or (prior.reason if prior else None))
        saved[identity] = item
        answers.pairs = list(saved.values())
        previous = save_labels(output, answers, previous)
    completed = sum(bool(item.label) for item in answers.pairs)
    print(f"已复核 {completed} / {total} 对，剩余 {total - completed} 对。")
