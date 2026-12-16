"""End-to-end scoring on synthetic, isolated studies. No provider credentials or paid work."""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples/scaling"))
import matrix


class MatrixTests(unittest.TestCase):
    def test_frozen_balanced_design_and_isolated_worker_material(self):
        design = matrix.locked()
        rows = list(matrix.schedule(design))
        self.assertEqual(design["arms"], ["full", "no-evolution", "no-meta"])
        self.assertEqual(len(set(rows)), 12)
        self.assertEqual(len({row[0] for row in rows}), 2)
        self.assertEqual(design["points"], [6, 10, 22])
        for problem, repeat, arm in rows:
            public = matrix.question(design, problem)
            self.assertEqual(set(public), {"goal", "criterion", "cases", "sources"})
            self.assertEqual(len(public["cases"]), 6)
            self.assertNotIn("rule", str(public))
            self.assertNotIn("outcomes", str(public))
        for start in range(0, 12, 3):
            self.assertEqual({i[2] for i in rows[start:start+3]}, set(design["arms"]))

    def test_trial_goes_through_the_real_runtime_and_records_actual_budget(self):
        with tempfile.TemporaryDirectory() as folder:
            design = matrix.locked()
            trial = ("sequence", 1, "full")
            manifest = matrix.manifest(design)
            run = asyncio.run(matrix.execute(Path(folder) / "test", design, trial, manifest))
            self.assertEqual(run["state"]["captured"][:2], [6, 10])
            self.assertLessEqual(run["status"]["usage"]["calls"], 22)
            self.assertTrue(any(c["packet"]["action"] == "evolve" for c in run["calls"]))
            self.assertEqual(run["status"]["usage"]["unmetered"], len(run["calls"]))
            self.assertTrue(all(c["receipt"]["provider"] == "fixture" for c in run["calls"]))
            self.assertTrue(matrix.verify(run, trial, design, manifest))
            run["state"]["config"]["model"] = "different"
            with self.assertRaises(ValueError):
                matrix.verify(run, trial, design, manifest)


class MetricTests(unittest.TestCase):
    def test_invalid_values_do_not_become_hits_smaller_error_or_a_made_up_rank(self):
        import measure
        truth = measure.reveal(matrix.locked(True), "sequence")
        for bad in ["error", "1 to 4", "nan", "inf", "1e600", "3kg", "1_0"]:
            self.assertIsNone(measure.values(dict(forecasts=[dict(case_id=k, value=bad) for k in truth]),
                                             truth))
        unranked = dict(standings=dict(unrated=["H000001"], groups=[]))
        self.assertFalse(measure.leaders(unranked))
        self.assertFalse(measure.leaders(dict(standings=dict(unrated=[], groups=[
            [dict(id="A", elo=1230)], [dict(id="B", elo=1250)]]))))

    def test_old_errors_can_recur_but_a_reversal_is_not_the_same_error(self):
        import measure
        a = dict(at=2, errors={("q1", -1), ("q2", 1)}, exposure=0)
        b = dict(at=11, errors={("q1", -1), ("q2", -1)}, exposure=2)
        c = dict(at=19, errors=set(), exposure=3)
        self.assertIsNone(measure.recurrence([a])["fraction"])
        self.assertIsNone(measure.recurrence([dict(a, errors=set()), b])["fraction"])
        self.assertEqual(measure.recurrence([a, b, c])["fraction"], .5)
        self.assertTrue(measure.recurrence([a, b, c])["received_feedback"])

    def test_exact_frozen_and_early_termination_have_distinct_pair_counts(self):
        import measure
        with tempfile.TemporaryDirectory() as folder:
            design = matrix.locked(True)
            manifest = matrix.manifest(design)
            trial = ("sequence", 1, "full")
            run = asyncio.run(matrix.execute(Path(folder) / "run", design, trial, manifest))
            rows = measure.points(run, design, trial)
            self.assertEqual([r["at"] for r in rows], [6, 10, 22])
            self.assertIsNone(rows[0]["recommended_mae"])
            self.assertLess(rows[-1]["calls"], 22)
            self.assertFalse(rows[-1]["exact"])
            self.assertEqual(rows[-1]["proposals"], 3)
            self.assertEqual(len(rows[-1]["children"]), 1)
            self.assertEqual(rows[-1]["unmetered"], rows[-1]["calls"])
            self.assertIsNotNone(rows[-1]["recommended_mae"])
            run["status"]["status"] = "needs_resolution"
            self.assertEqual(measure.points(run, design, trial)[-1]["availability"], "missing")
            self.assertFalse(measure.points(run, design, trial)[-1].get("exact"))


    def test_tables_do_not_count_checkpoints_as_independent_trials(self):
        import readout
        import measure
        with tempfile.TemporaryDirectory() as folder:
            design = matrix.locked(True)
            trial = ("sequence", 1, "full")
            run = asyncio.run(matrix.execute(Path(folder) / "run", design, trial, matrix.manifest(design)))
        rows = measure.points(run, design, trial)
        count = len(run["calls"])
        self.assertEqual(readout.totals(rows)["full"]["calls"], count)
        self.assertEqual(readout.totals(rows)["full"]["early"], 1)
        self.assertIsNone(rows[0]["recommended_mae"])
        self.assertEqual(readout.score(rows[0]), "未选出")
        self.assertIn("沿用", readout.score(rows[-1]))
        run["status"]["status"] = "needs_resolution"
        failed = measure.points(run, design, trial)
        self.assertEqual(readout.score(failed[-1]), "缺测")
        self.assertEqual(readout.totals(failed)["full"]["missing"], 1)
        self.assertIsNone(readout.totals(failed)["full"]["mae"])
        groups = ("full", 22), ("full", 10)
        pair = measure.pairs(rows, *groups, "recommended_mae")
        same = measure.pairs(rows, *groups, "recommended_mae", exact=True)
        text = readout.render(dict(provider="fixture", outcomes=rows, comparisons=[pair, same]))
        self.assertIn("离线", text)
        self.assertIn("1/1", text)
        self.assertIn("0/1", text)
        self.assertIn("H000003", text)
        self.assertNotIn("None", text)


class ReviewerTests(unittest.TestCase):
    def test_blinding_linkage_and_human_declarations(self):
        import reviewers
        import copy
        design = matrix.locked()
        trial = ("sequence", 1, "full")
        manifest = matrix.manifest(design)
        with tempfile.TemporaryDirectory() as folder:
            run = asyncio.run(matrix.execute(Path(folder) / "run", design, trial, manifest))
            pack, private = reviewers.blind([(trial, run)])
        self.assertEqual(len(pack["items"]), 3)
        raw = matrix.encode(pack)
        for token in ["H00000", "sequence-1-full", "admit", "evolve", "feedback", "winner",
                      "elo", "notebook", "context", "parents", "job", "experimenter"]:
            self.assertNotIn(token, raw)
        self.assertEqual(len(private["mapping"]), 3)
        first = pack["items"][0]["code"]
        response = dict(pack=pack["pack"], reviewer="synthetic tester", independent=True,
                        prior_access=False, conflict="none", ratings=[
                            dict(code=first, correctness=1, falsifiability=0, increment=2,
                                 evidence="controlled test", reason="example")])
        result = reviewers.link(pack, private, [response])
        self.assertEqual(result["missing"], 2)
        self.assertEqual(result["declared_blind"], 1)
        self.assertEqual(reviewers.link(pack, private, [dict(response, prior_access=True)])["declared_blind"], 0)
        with self.assertRaises(ValueError):
            reviewers.link(pack, private, [response, response])
        bad = copy.deepcopy(response)
        bad["ratings"][0]["increment"] = 3
        with self.assertRaises(ValueError):
            reviewers.link(pack, private, [bad])
        pack["items"][0]["proposal"]["claim"] += " edited"
        with self.assertRaises(ValueError):
            reviewers.link(pack, private, [response])


class IsolationTests(unittest.TestCase):
    def test_task_local_shell_files_do_not_cross_into_the_other_jury_or_proposal(self):
        from unittest.mock import patch
        from fit import TrainingFit
        design = matrix.locked()
        manifest = matrix.manifest(design, codex=True, model="mock-model", prefer_mxc=True)
        folders, execution = [], TrainingFit()

        class FakeCodex:
            def __init__(self, model, *, project, profile, prefer_mxc):
                self.model = model
                self.prefer = prefer_mxc
                self.project = Path(project)
                self.name = "codex"

            async def complete(self, packet):
                if not self.prefer or set(p.name for p in self.project.iterdir()) != {"question.json"}:
                    raise AssertionError("role received another role's scratchpad")
                folders.append(self.project)
                (self.project / "scratch.txt").write_text("not for the next role", encoding="utf-8")
                answer, receipt = await execution.complete(packet)
                receipt.update(provider="codex", requested_model=self.model)
                return answer, receipt

        with tempfile.TemporaryDirectory() as folder, patch.object(matrix, "Codex", FakeCodex):
            run = asyncio.run(matrix.execute(Path(folder) / "run", design,
                                             ("sequence", 1, "full"), manifest))
        self.assertEqual(run["status"]["status"], "complete")
        self.assertEqual(len(set(folders)), len(run["calls"]))
        self.assertFalse(any(p.exists() for p in folders))
        self.assertEqual(len(folders), 21)


class PortableResultsTests(unittest.TestCase):
    def test_portable_archive_recomputes_all_checkpoints_and_keeps_failures(self):
        import contextlib
        import gzip
        import io
        from types import SimpleNamespace
        import measure
        import recording
        import reviewers
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "trials"
            archive = root.parent / "records.json.gz"
            args = SimpleNamespace(folder=root, resume=False, codex=False,
                                   model=None, profile=None, prefer_mxc=False)
            from fit import TrainingFit
            from unittest.mock import patch
            normal = TrainingFit.complete
            aborted = False

            async def interrupt_one(worker, packet):
                nonlocal aborted
                if packet["action"] == "reply" and not aborted:
                    aborted = True
                    raise TimeoutError("controlled unavailable call")
                return await normal(worker, packet)

            with contextlib.redirect_stdout(io.StringIO()), patch.object(TrainingFit, "complete", interrupt_one):
                asyncio.run(matrix.run(args))
            original = measure.collect(root)
            missing = [row for row in original["outcomes"] if row["availability"] == "missing"]
            self.assertEqual([row["at"] for row in missing], [10, 22])
            self.assertTrue(all(row["failed"] == 1 and row["calls"] == 8 for row in missing))
            recording.save(root, archive)
            self.assertEqual(measure.collect(archive), original)
            self.assertEqual(len(original["outcomes"]), 36)
            reviewers.prepare(archive, root.parent / "blind")
            self.assertTrue((root.parent / "blind" / "private.json").is_file())
            with self.assertRaises(FileExistsError):
                recording.save(root, archive)
            data = matrix.decode(gzip.decompress(archive.read_bytes()))
            self.assertNotIn('"ticket":', matrix.encode(data))
            task = data["runs"][data["plan"]["schedule"][0]]
            task["calls"][0]["result"]["question"] = "changed after the run"
            data["checksum"] = matrix.digest(data["runs"])
            archive.write_bytes(gzip.compress(matrix.encode(data).encode(), mtime=0))
            with self.assertRaisesRegex(ValueError, "settlement"):
                measure.collect(archive)


class RecordedTrials(unittest.TestCase):
    def test_real_scoring_keeps_missing_outcomes_abstentions_and_actual_denominators(self):
        import hashlib
        import measure
        import readout
        root = ROOT / "examples/scaling"
        archive = root / "real-v1.json.gz"
        self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(),
                         "ea4f0bc00f247abcd8da7bea6b100e8e17bae95c2d800ea8d323318e5ac9bc08")
        results = measure.collect(archive)
        self.assertEqual(results["provider"], "codex")
        self.assertEqual(readout.render(results), (root / "real-results.md").read_text(encoding="utf-8"))
        rows = results["outcomes"]
        self.assertEqual(len(rows), 36)
        self.assertEqual([sum(r["availability"] == key for r in rows)
                          for key in ("frozen", "early", "missing")], [26, 7, 3])
        costs = readout.totals(rows)
        self.assertEqual(sum(r["calls"] for r in costs.values()), 231)
        self.assertEqual(sum(r["unmetered"] for r in costs.values()), 1)
        self.assertEqual(sum(r["reported_tokens"] for r in costs.values()), 12212954)
        self.assertEqual(set(costs), {"full", "no-evolution", "no-meta"})
        self.assertTrue(all(c["valid"] == 0 for c in costs.values()))
        group = [r for r in rows if r["arm"] == "full" and r["at"] == 22]
        self.assertEqual([r["best_seen_mae"] for r in group], [0] * 4)
        self.assertEqual(sum(r["multiple"] for r in group), 2)
        self.assertEqual(sum(len(r.get("children", [])) for r in rows), 0)
        for arm, valid, broader in [("no-meta", 4, 2), ("no-evolution", 3, 1)]:
            paired = measure.pairs(rows, ("full", 22), (arm, 22), "useful_signatures")
            self.assertEqual((paired["valid"], paired["positive"]), (valid, broader))
            self.assertEqual(measure.pairs(rows, ("full", 22), (arm, 22), "recommended_mae")["valid"], 0)
        lost = [r for r in rows if r["problem"] == "mixture" and r["repeat"] == 2
                and r["arm"] == "no-evolution"]
        self.assertEqual([r["availability"] for r in lost], ["missing"] * 3)
