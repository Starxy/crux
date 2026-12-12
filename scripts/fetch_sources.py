#!/usr/bin/env python3
"""Explicitly fetch selected upstream sources; never installs or runs upstream code."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[1] / 'references'
ITEMS = {s['id']: s for s in json.loads((ROOT/'sources.json').read_text(encoding='utf-8'))['sources']}


def sha256(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest() if hasattr(hashlib, 'file_digest') else hashlib.sha256(f.read()).hexdigest()


def record(item, **fields):
    data = {'time_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'id': item['id'], 'url': item['url'], **fields}
    with (ROOT/'acquisition-log.jsonl').open('a', encoding='utf-8') as f:
        f.write(json.dumps(data, ensure_ascii=False)+'\n')


def git_commit(path):
    return subprocess.check_output(['git','-C',str(path),'rev-parse','HEAD'], text=True, timeout=15).strip()


def fetch(item):
    kind = item['kind']
    if kind == 'link':
        print(f"{item['id']}: documentation link, open manually: {item['url']}")
        return
    dest = ROOT / item['path']
    if kind == 'included':
        digest = sha256(dest)
        if digest != item['sha256']:
            raise ValueError(f'checksum mismatch: {dest}')
        print(f"{item['id']}: included PDF verified")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        if kind == 'git':
            commit = git_commit(dest)
            record(item, status='already_exists', commit=commit, path=item['path'])
            print(f"{item['id']}: already exists at {commit}; not overwritten")
        else:
            with dest.open('rb') as f:
                if not f.read(5) == b'%PDF-':
                    raise ValueError(f'existing file is not a PDF: {dest}')
            record(item, status='already_exists', sha256=sha256(dest), path=item['path'])
            print(f"{item['id']}: already exists; not overwritten")
        return
    # Keep partial downloads/clones away from the final destination.
    with tempfile.TemporaryDirectory(prefix='.fetch-', dir=dest.parent) as temp:
        staging = Path(temp) / 'material'
        if kind == 'pdf':
            req = urllib.request.Request(item['url'], headers={'User-Agent':'ResearchHarnessSourceFetch/0.1'})
            with urllib.request.urlopen(req, timeout=45) as response, staging.open('wb') as out:
                shutil.copyfileobj(response, out)
            with staging.open('rb') as f:
                if f.read(5) != b'%PDF-':
                    raise ValueError('response is not a PDF; use official page to download manually')
            digest = sha256(staging)
            if dest.exists():
                raise FileExistsError(dest)
            staging.rename(dest)
            record(item, status='fetched', sha256=digest, path=item['path'])
            print(f"{item['id']}: PDF saved, sha256={digest}")
        elif kind == 'git':
            if not shutil.which('git'):
                raise RuntimeError('Git is required for cloning')
            # No submodules, no installation; disable automatic interactive credential prompts.
            env = dict(os.environ, GIT_TERMINAL_PROMPT='0')
            subprocess.run(['git','clone','--depth','1','--no-recurse-submodules',item['url'],str(staging)], check=True, timeout=600, env=env)
            commit = git_commit(staging)
            if dest.exists():
                raise FileExistsError(dest)
            staging.rename(dest)
            record(item, status='fetched', commit=commit, path=item['path'])
            print(f"{item['id']}: cloned, commit={commit}")
        else:
            raise ValueError(f'unknown source type {kind}')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--list', action='store_true', help='list original sources without network access')
    p.add_argument('--fetch', nargs='+', metavar='ID', help='explicitly select source IDs to fetch')
    args = p.parse_args()
    if args.list or not args.fetch:
        for item in ITEMS.values():
            print(f"{item['id']} [{item['kind']}] {item['title']} — {item['url']}")
    if not args.fetch:
        return 0
    unknown = [i for i in args.fetch if i not in ITEMS]
    if unknown:
        p.error('unknown ID(s): '+', '.join(unknown))
    failed = False
    for id in dict.fromkeys(args.fetch):
        try:
            fetch(ITEMS[id])
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as e:
            failed = True
            record(ITEMS[id],status='failed',error=str(e))
            print(f"{id}: failed: {e}",file=sys.stderr)
    return int(failed)

if __name__ == '__main__':
    raise SystemExit(main())
