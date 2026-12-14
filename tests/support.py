"""Offline fixtures for the public hypothesis workflow."""
import io
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from crux.adapters.base import Response
from crux.adapters.fake import FakeAdapter
from crux.cli import main
from crux.config import Config
from crux.files import encode, load_inputs, parse_json
from crux.storage import RunSpec, now

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "co-scientist"


def invoke(*args, expected=0):
    stdout, stderr = io.StringIO(), io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        status = main([str(a) for a in args])
    if status != expected:
        raise AssertionError(f"CLI returned {status}: {stdout.getvalue()} {stderr.getvalue()}")
    return stdout.getvalue()


def spec(workflow="ideate", *, with_evidence=True, **config):
    return RunSpec(
        workflow=workflow, backend="fake", created_at=now(),
        inputs=load_inputs(EXAMPLE / "research-goal.md", "demo",
                           EXAMPLE / "evidence.json" if with_evidence else None, None),
        config=Config.model_validate(config),
    )


def small(workflow="ideate", **options):
    return spec(workflow, generation={"workers": 1, "ideas_per_worker": 1},
                evolution={"max_rounds": 0}, **options)


class Fault(FakeAdapter):
    """Corrupt the first full review."""
    def __init__(self, mode):
        self.mode = mode

    async def invoke(self, request, *, workdir):
        response = await super().invoke(request, workdir=workdir)
        if request.role != "full" or workdir.name != "1":
            return response
        if self.mode == "exit":
            return Response(response.body, exit_code=2, stderr=b"denied")
        if self.mode == "invalid":
            return Response(b'{"reviews": [')
        data = parse_json(response.body.decode())
        data["reviews"][0].update({
            "unknown": {"supporting_evidence": ["E99"]},
            "wrong": {"target_id": "Q999"},
            "adverse": {"verdict": "reject", "weaknesses": ["error"]},
        }[self.mode])
        return Response(encode(data))
