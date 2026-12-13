"""The online flag is a command-line capability, never read from a source file."""

import json
from pathlib import Path
from typing import Literal

from ..bundles import load, publish, snapshot
from ..files import encode
from ..models import Record
from . import search
from .sources import PROVIDERS


class Packet(Record):
    version: Literal[1] = 1
    search: search.Search


def render(packet: Packet):
    works, report = search.index(packet.search)
    files = {"snapshot.json": encode(packet.model_dump(exclude_none=True))}
    files.update(search.output(packet.search, works, report))
    summary = {k: v for k, v in report.items() if k not in ("queries", "timestamp")}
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
    verify = actions.add_parser("verify", help="本地重放并核对全部派生产物")
    verify.add_argument("directory", type=Path)
    verify.add_argument("--sha256", help="独立保留的清单哈希")


def command(args):
    if args.action == "verify":
        _, summary, sha = read(args.directory, args.sha256)
        print(json.dumps(dict(summary, verified=True, sha256=sha), ensure_ascii=False))
        return 0
    if args.out.exists() or args.out.is_symlink():
        raise ValueError("choose a new output directory")
    result = search.run(args.query, args.doi, args.arxiv, args.source, args.limit, args.catalog, args.expect)
    files, summary = render(Packet(search=result))
    sha = publish(args.out, files)
    print(json.dumps(dict(summary, sha256=sha), ensure_ascii=False))
    return 1 if summary["status"] in ("partial", "failed") else 0
