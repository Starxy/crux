"""The online flag is a command-line capability, never read from a source file."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import Field

from ..bundles import load, manifest_bytes, publish, snapshot
from ..files import digest, encode, read_json
from ..models import Record
from . import audit, forms, gaps, search
from .documents import Collection, collect, extract
from .sources import PROVIDERS, normalize


class Origin(Record):
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    version: Literal[1, 2]
    timestamp: str
    expected: list[str]
    count: int = Field(ge=1, le=12)


class Packet(Record):
    version: Literal[1, 2] = 2
    search: search.Search
    origins: list[Origin] | None = Field(default=None, min_length=2, max_length=12)
    collection: Collection | None = None
    checks: list[audit.Check] | None = None
    questions: list[gaps.Question] | None = None


def merge(inputs: list[list[str]], expected: list[str]) -> Packet:
    if not 2 <= len(inputs) <= 12 or len({sha for _, sha in inputs}) != len(inputs):
        raise ValueError("merge 2 to 12 distinct original search snapshots")
    origins, results, known = [], [], []
    for path, sha in inputs:
        source, _, _ = read(Path(path), sha)
        if source.collection is not None or source.origins:
            raise ValueError("merge original searches before screening")
        batch = source.search
        results.extend(batch.results)
        if len(results) > 12:
            raise ValueError("a merged search supports at most 12 provider requests, including failures")
        origins.append(Origin(sha256=sha, version=source.version, timestamp=batch.timestamp,
                              expected=batch.expected, count=len(batch.results)))
        known.extend(batch.expected)
    keys = [normalize(e) for e in expected] if expected else known
    return Packet(search=search.Search(timestamp=datetime.now(UTC).isoformat(), results=results,
                                       expected=list(dict.fromkeys(keys))), origins=origins)


def bind_origins(packet: Packet, report: dict):
    origins = packet.origins
    if (sum(b.count for b in origins) != len(packet.search.results)
            or len({b.sha256 for b in origins}) != len(origins)):
        raise ValueError("invalid merged search history")
    offset = 0
    for batch in origins:
        source = search.Search(timestamp=batch.timestamp, expected=batch.expected,
                               results=packet.search.results[offset:offset + batch.count])
        original, _ = render(Packet(version=batch.version, search=source))
        if digest(manifest_bytes(original)) != batch.sha256:
            raise ValueError("merged records do not reconstruct the source search")
        for i in range(batch.count):
            report["queries"][offset+i].update(search_sha256=batch.sha256, searched_at=batch.timestamp,
                                               original_query=f"Q{i+1:03d}")
        offset += batch.count


def render(packet: Packet):
    if packet.questions is not None and not packet.checks:
        raise ValueError("gap analysis requires audited claims")
    works, report = search.index(packet.search)
    if packet.origins:
        bind_origins(packet, report)
    files = {"snapshot.json": encode(packet.model_dump(exclude_none=True))}
    files.update(search.output(packet.search, works, report))
    summary = {k: v for k, v in report.items() if k not in ("queries", "timestamp")}
    if packet.collection is not None:
        texts = extract(works, packet.collection)
        if packet.version == 1:
            # Original packets predate HTML region labels. Still apply current audit restrictions.
            legacy = {k: dict(doc, passages={pid: {"locator": row["locator"], "text": row["text"]}
                                            for pid, row in doc["passages"].items()})
                      for k, doc in texts.items()}
            files["documents.json"] = encode(legacy)
        else:
            files["documents.json"] = encode(texts)
        files["screen.json"] = encode([c.model_dump() for c in packet.collection.choices])
        summary.update(included=len(texts), full_texts=sum(t["access"] == "body" for t in texts.values()),
                       unavailable={k: t["error"] for k, t in texts.items() if t["error"]})
        if packet.checks is not None:
            records, result = audit.evaluate(packet.checks, packet.collection, works, texts, report)
            summary.update(result["metrics"])
            files.update({"evidence.json": encode(records), "audit.json": encode(result),
                          "report.md": audit.report(result)})
            if packet.questions is not None:
                analysis = gaps.analyze(packet.questions, result, packet.collection, texts, report)
                files.update({"gaps.json": encode(analysis), "gaps.md": gaps.report(analysis)})
                summary["gaps"] = {k: v["disposition"] for k, v in analysis["questions"].items()}
    elif packet.checks is not None:
        raise ValueError("audit requires screened sources")
    return files, summary


def read(path: Path, sha: str | None = None):
    content, identity = load(path, sha)
    packet = Packet.model_validate(snapshot(content))
    files, summary = render(packet)
    if files != content:
        raise ValueError("literature outputs do not replay from the snapshot")
    return packet, summary, identity


def register(commands):
    lit = commands.add_parser("literature", help="文献检索、来源复查和离线重放")
    actions = lit.add_subparsers(required=True, dest="action")
    cmd = actions.add_parser("search", help="保存查询及响应。必须选择本地题录或显式联网")
    cmd.add_argument("out", type=Path, help="新目录")
    for option, help_text in [("query", "检索词"), ("doi", "准确 DOI"), ("arxiv", "预印本 ID"),
                              ("expect", "已知应找回的标识")]:
        cmd.add_argument("--" + option, action="append", default=[], help=help_text + "，可重复")
    mode = cmd.add_mutually_exclusive_group(required=True)
    mode.add_argument("--catalog", type=Path, help="本地 JSON 题录数组")
    mode.add_argument("--online", action="store_true", help="向选定公共数据库发送查询和标识")
    cmd.add_argument("--source", choices=PROVIDERS, action="append", default=[], help="默认所有适用来源")
    cmd.add_argument("--limit", type=int, default=5, help="每个来源每次取回条数上限，1 至 25")
    cmd.add_argument("--pages", type=int, default=1, help="每个关键词与来源的页数上限，合计不超过 12 次请求")
    combine = actions.add_parser("merge", help="离线合并初查和补检，保留原批次与失败记录")
    combine.add_argument("out", type=Path)
    combine.add_argument("--input", nargs=2, metavar=("SEARCH", "SHA256"), action="append", required=True,
                         help="原始检索目录与清单哈希，重复指定至少两次")
    combine.add_argument("--expect", action="append", default=[], help="覆盖各批次的已知标识并集，可重复")
    verify = actions.add_parser("verify", help="本地重放并核对全部派生产物")
    verify.add_argument("directory", type=Path)
    verify.add_argument("--sha256", help="独立保留的清单哈希")
    for action, title in [("prepare", "为当前检索或采集快照生成待填写的筛选表或主张核查表"),
                          ("collect", "筛选并定位原文"), ("find", "离线查找原文片段"),
                          ("audit", "核对逐条主张、原文定位与反证，导出摘记"),
                          ("gaps", "对照局限、已覆盖主张与反例，保留检索缺口")]:
        step = actions.add_parser(action, help=title)
        step.add_argument("directory", type=Path)
        step.add_argument("--sha256", help="核对上一步清单哈希")
        if action == "prepare":
            step.add_argument("out", type=Path, help="新目录")
            step.add_argument("--claim", action="append", default=[], help="采集后指定待查主张，可重复")
        elif action == "collect":
            step.add_argument("screen", type=Path, help="已填写的筛选记录 JSON")
            step.add_argument("out", type=Path, help="新目录")
            step.add_argument("--documents", type=Path, help="允许读取筛选表引用的本地文本或 PDF 的根目录")
            step.add_argument("--online", action="store_true", help="按 arXiv 或 PMC 标识请求公开正文")
        elif action == "audit":
            step.add_argument("checks", type=Path, help="核查表或逐项核查记录 JSON 数组")
            step.add_argument("out", type=Path, help="新目录")
        elif action == "gaps":
            step.add_argument("questions", type=Path, help="局限和最近工作对照 JSON 数组")
            step.add_argument("out", type=Path, help="新目录")
        else:
            step.add_argument("term")
            step.add_argument("--work", help="限定来源编号")
            step.add_argument("--limit", type=int, default=10, choices=range(1, 51), metavar="1..50")


def command(args):
    if args.action == "verify":
        _, summary, sha = read(args.directory, args.sha256)
        print(json.dumps(dict(summary, verified=True, sha256=sha), ensure_ascii=False))
        return 0
    if args.action == "find":
        packet, _, _ = read(args.directory, args.sha256)
        if packet.collection is None:
            raise ValueError("collect documents before searching passages")
        works, _ = search.index(packet.search)
        texts = extract(works, packet.collection)
        if args.work and args.work not in texts:
            raise ValueError("unknown work")
        matches = [{"work": key, "access": doc["access"], "passage": pid, **block}
                   for key, doc in texts.items() if not args.work or args.work == key
                   for pid, block in doc["passages"].items()
                   if block.get("access") != "metadata" and args.term.casefold() in block["text"].casefold()]
        print(json.dumps({"count": len(matches), "matches": matches[:args.limit]}, ensure_ascii=False))
        return 0
    if args.out.exists() or args.out.is_symlink():
        raise ValueError("choose a new output directory")
    if args.action == "prepare":
        packet, _, sha = read(args.directory, args.sha256)
        if packet.checks is not None:
            raise ValueError("prepare from a search or collection snapshot")
        result = forms.prepare(packet.search, packet.collection, sha, args.out, args.claim)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if args.action == "search":
        result = search.run(args.query, args.doi, args.arxiv, args.source, args.limit, args.catalog,
                            args.expect, args.pages)
        packet = Packet(search=result)
    elif args.action == "merge":
        packet = merge(args.input, args.expect)
    elif args.action == "gaps":
        packet, _, _ = read(args.directory, args.sha256)
        if not packet.checks or packet.questions is not None:
            raise ValueError("start from a completed audit")
        data = read_json(args.questions)
        if not isinstance(data, list):
            raise ValueError("gap analyses must be an array")
        packet.questions = [gaps.Question.model_validate(row) for row in data]
    elif args.action == "audit":
        packet, _, sha = read(args.directory, args.sha256)
        if packet.collection is None or packet.checks is not None:
            raise ValueError("audit from a collection snapshot")
        data = forms.read_rows(args.checks, sha, "checks")
        packet.checks = [audit.Check.model_validate(c) for c in data]
    else:
        packet, _, sha = read(args.directory, args.sha256)
        if packet.collection is not None:
            raise ValueError("collect from a search snapshot")
        works, _ = search.index(packet.search)
        choices = forms.read_rows(args.screen, sha, "choices")
        packet.collection = collect(works, choices, args.documents, args.online)
    packet.version = 2
    files, summary = render(packet)
    sha = publish(args.out, files)
    print(json.dumps(dict(summary, sha256=sha), ensure_ascii=False))
    return 1 if summary["status"] in ("partial", "failed") or summary.get("unavailable") else 0
