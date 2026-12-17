"""Offline contract tests; run with unittest without pytest, services, or credentials."""

from collections import Counter
from contextlib import redirect_stderr
from copy import deepcopy
import csv
from io import StringIO
from itertools import count
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from enterprise_rag.evaluation import ablation
from enterprise_rag.evaluation.ablation_offline import OfflineBackend


class RecordingOffline(OfflineBackend):
    def __init__(self, dataset, documents):
        super().__init__(dataset, documents)
        self.calls = Counter()
        self.inputs = []

    def retrieve(self, question, retrieval):
        self.calls["retrieve"] += 1
        self.inputs.append(("retrieve", question, retrieval))
        return super().retrieve(question, retrieval)

    def generate(self, question, candidates):
        self.calls["generate"] += 1
        self.inputs.append(("generate", question, deepcopy(candidates)))
        return super().generate(question, candidates)

    def review(self, question, answer, candidates):
        self.calls["review"] += 1
        self.inputs.append(("review", question, deepcopy(candidates)))
        return super().review(question, answer, candidates)


class FaultBackend:
    metadata = {"kind": "test-fault"}

    def retrieve(self, question, retrieval):
        return {"strategy": retrieval, "candidates": [], "review_candidates": []}

    def generate(self, question, candidates):
        raise ablation.AblationError("chat_timeout")

    def review(self, question, answer, candidates):
        raise AssertionError("generation failure must skip review")


def configuration(questions, retrievals=("vector",), reviews=("off", "gate"), repeats=1):
    return {
        "variants": [f"{r}/{v}" for r in retrievals for v in reviews],
        "question_ids": [q["id"] for q in questions],
        "question_sha256": {q["id"]: ablation.digest(q) for q in questions},
        "repeats": repeats,
        "notice": ablation.OFFLINE_NOTICE,
        "run_id": "unittest-ablation",
    }


def answer(text, reason=None):
    return {
        "answer_status": "insufficient_evidence" if reason else "answered",
        "answer": text,
        "claims": [] if reason else [{"text": text, "evidence_ids": ["fixture"]}],
        "refusal_reason": reason,
    }


def sample(question, response, *, review="off", elapsed=1.0):
    return {
        "variant": f"vector/{review}", "retrieval": "vector", "review": review,
        "repeat": 0, "question": deepcopy(question),
        "status": response["answer_status"] if response else "error", "answer": deepcopy(response),
        "draft": deepcopy(response), "draft_sha256": ablation.digest(response) if response else None,
        "search": {"strategy": "vector", "candidates": [], "review_candidates": []},
        "error_code": None if response else "chat_timeout",
        "phases_ms": {"retrieval": elapsed}, "latency_ms": elapsed,
    }


class AblationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dataset, cls.questions, cls.documents = ablation.load_development()
        cls.answerable = next(q for q in cls.questions if q["id"] == "os-lru")
        cls.refusal = next(q for q in cls.questions if q["expected_refusal"] == "no_answer")
        cls.expired = next(q for q in cls.questions if q["expected_refusal"] == "expired")
        cls.backend = RecordingOffline(cls.dataset, cls.documents)
        cls.backend.validate_gold(cls.questions)
        cls.rows = list(ablation.run_samples(cls.backend, cls.questions,
                                             list(ablation.RETRIEVALS), list(ablation.REVIEWS)))
        cls.run_call_counts = cls.backend.calls.copy()
        cls.config = configuration(cls.questions, ablation.RETRIEVALS, ablation.REVIEWS)
        (ablation.ROOT / "runs").mkdir(exist_ok=True)

    def temporary_run(self):
        return tempfile.TemporaryDirectory(prefix="unittest-ablation-", dir=ablation.ROOT / "runs")

    def test_eight_variants_pair_thirty_development_questions_and_share_drafts(self):
        self.assertEqual(len(self.rows), 8 * 30)
        self.assertEqual(self.run_call_counts, {"retrieve": 4 * 30, "generate": 4 * 30, "review": 4 * 30})
        self.assertEqual(Counter(r["variant"] for r in self.rows), dict.fromkeys(self.config["variants"], 30))
        indexed = {(r["retrieval"], r["question"]["id"], r["review"]): r for r in self.rows}
        for retrieval in ablation.RETRIEVALS:
            for q in self.questions:
                off, gate = (indexed[retrieval, q["id"], v] for v in ablation.REVIEWS)
                self.assertEqual(off["draft"], gate["draft"])
                self.assertEqual(off["draft_sha256"], gate["draft_sha256"])
                self.assertEqual(off["search"], gate["search"])
                self.assertNotIn("review_policy", off["phases_ms"])
                self.assertEqual(off["phases_ms"], {k: v for k, v in gate["phases_ms"].items()
                                                   if k != "review_policy"})
                self.assertAlmostEqual(gate["latency_ms"], off["latency_ms"] + gate["phases_ms"]["review_policy"])
        report = ablation.aggregate(self.config, self.rows)
        for group in report["groups"].values():
            self.assertEqual(group["samples"], 30)
            self.assertEqual(group["errors"], 0)
            self.assertEqual(group["answer_accuracy"]["denominator"], 17)
            self.assertEqual(group["correct_refusal"]["denominator"], 13)
            self.assertEqual(group["refusal_reason_accuracy"]["denominator"], 13)
            self.assertEqual(group["latency_ms"]["n"], 30)

    def test_backend_only_receives_question_text_and_retrieved_candidates(self):
        for phase, text, payload in self.backend.inputs:
            self.assertIsInstance(text, str)
            if phase == "retrieve":
                self.assertIn(payload, ablation.RETRIEVALS)
            else:
                self.assertIsInstance(payload, list)
                for passage in payload:
                    self.assertFalse({"gold_answer", "facts", "expected_refusal", "answerable"} & passage.keys())
        # Inference is invariant to labels; labels are only consumed by validation/scoring.
        changed = deepcopy(self.questions)
        for q in changed:
            q["gold_answer"] = "label sentinel never supplied to inference"
            q["facts"] = []
            q["answerable"] = not q["answerable"]
            q["expected_refusal"] = "expired"
        other = list(ablation.run_samples(OfflineBackend(self.dataset, self.documents), changed,
                                          list(ablation.RETRIEVALS), list(ablation.REVIEWS)))
        for before, after in zip(self.rows, other, strict=True):
            for key in ("variant", "draft", "draft_sha256", "answer", "search", "error_code"):
                self.assertEqual(before[key], after[key], key)

    def test_bm25_has_no_vector_query_and_surrogates_are_explicit(self):
        with patch("enterprise_rag.evaluation.ablation_offline.vector", side_effect=AssertionError("vector branch")):
            result = self.backend.retrieve(self.answerable["question"], "bm25")
        self.assertEqual(result["query_embedding_calls"], 0)
        self.assertEqual(result["vector_ids"], [])
        self.assertTrue(result["lexical_ids"])
        self.assertEqual(result["strategy"], "mock_bm25")
        self.assertEqual(self.backend.metadata["kind"], "contract_fixture")
        self.assertIn("NOT BM25S", self.backend.metadata["lexical"])
        self.assertIn("NOT BGE", self.backend.metadata["rerank"])

    def test_seed_and_repeat_identifiers_keep_pairs_complete(self):
        first = list(ablation.run_samples(OfflineBackend(self.dataset, self.documents), self.questions[:2],
                                          ["vector", "bm25"], ["off", "gate"], seed=7, repeats=2))
        second = list(ablation.run_samples(OfflineBackend(self.dataset, self.documents), self.questions[:2],
                                           ["vector", "bm25"], ["off", "gate"], seed=7, repeats=2))
        signature = lambda rows: [(r["variant"], r["question"]["id"], r["repeat"], r["draft_sha256"]) for r in rows]
        self.assertEqual(signature(first), signature(second))
        result = ablation.aggregate(configuration(self.questions[:2], ["vector", "bm25"], repeats=2), first)
        self.assertTrue(all(g["samples"] == 4 for g in result["groups"].values()))

    def test_failures_and_timeouts_remain_in_metric_denominators_and_latency(self):
        clock = count()
        with patch.object(ablation, "perf_counter", side_effect=lambda: next(clock) / 1000):
            rows = list(ablation.run_samples(FaultBackend(), [self.answerable, self.refusal],
                                             ["vector"], ["off", "gate"]))
        groups = ablation.aggregate(configuration([self.answerable, self.refusal]), rows)["groups"]
        self.assertEqual(len(rows), 4)
        for row in rows:
            self.assertEqual(row["status"], "error")
            self.assertEqual(row["error_code"], "chat_timeout")
            self.assertAlmostEqual(row["latency_ms"], 2.0)
            self.assertEqual(set(row["phases_ms"]), {"retrieval", "generation_binding"})
        for group in groups.values():
            self.assertEqual(group["errors"], 2)
            self.assertEqual(group["answer_accuracy"], {"numerator": 0, "denominator": 1, "value": 0.0})
            self.assertEqual(group["correct_refusal"], {"numerator": 0, "denominator": 1, "value": 0.0})
            self.assertEqual(group["latency_ms"]["n"], 2)
            self.assertAlmostEqual(group["latency_ms"]["p95"], 2.0)

    def test_review_unavailable_is_not_a_correct_refusal(self):
        row = sample(self.refusal, answer("review failed", "review_unavailable"))
        self.assertEqual(ablation.score(row), {
            "answer_accuracy": None, "correct_refusal": False, "refusal_reason_accuracy": False,
        })
        group = ablation.aggregate(configuration([self.refusal], reviews=["off"]), [row])["groups"]["vector/off"]
        self.assertEqual(group["review_faults"], 1)
        self.assertEqual(group["errors"], 0)
        self.assertEqual(group["correct_refusal"]["value"], 0)

    def test_review_timeout_only_fails_gate_and_keeps_measured_elapsed_time(self):
        backend = OfflineBackend(self.dataset, self.documents)
        clock = count()
        with patch.object(backend, "review", side_effect=ablation.AblationError("chat_timeout")):
            with patch.object(ablation, "perf_counter", side_effect=lambda: next(clock) / 1000):
                rows = list(ablation.run_samples(backend, [self.answerable], ["vector"], ["off", "gate"]))
        off, gate = rows
        self.assertNotEqual(off["status"], "error")
        self.assertEqual(gate["status"], "error")
        self.assertEqual(gate["error_code"], "chat_timeout")
        self.assertEqual(off["draft_sha256"], gate["draft_sha256"])
        self.assertEqual(off["draft"], gate["draft"])
        self.assertAlmostEqual(off["latency_ms"], 2.0)
        self.assertAlmostEqual(gate["latency_ms"], 3.0)
        result = ablation.aggregate(configuration([self.answerable]), rows)
        self.assertEqual(result["groups"]["vector/gate"]["errors"], 1)
        self.assertEqual(result["groups"]["vector/gate"]["answer_accuracy"]["denominator"], 1)

    def test_review_mutation_does_not_change_shared_upstream_draft(self):
        backend = OfflineBackend(self.dataset, self.documents)
        def mutating_review(question, response, candidates):
            response["answer"] = "mutated reviewer output"
            return response
        with patch.object(backend, "review", side_effect=mutating_review):
            off, gate = list(ablation.run_samples(backend, [self.answerable], ["vector"], ["off", "gate"]))
        self.assertEqual(gate["answer"]["answer"], "mutated reviewer output")
        self.assertNotEqual(off["answer"]["answer"], "mutated reviewer output")
        self.assertEqual(off["draft"], gate["draft"])
        self.assertEqual(off["draft_sha256"], ablation.digest(off["draft"]))
        ablation.aggregate(configuration([self.answerable]), [off, gate])

    def test_backend_exception_details_are_not_persisted(self):
        backend = OfflineBackend(self.dataset, self.documents)
        error = ablation.AblationError("https://private.invalid/credential")
        with patch.object(backend, "retrieve", side_effect=error):
            rows = list(ablation.run_samples(backend, [self.answerable], ["vector"], ["off", "gate"]))
        self.assertTrue(all(r["error_code"] == "backend_error" for r in rows))
        self.assertNotIn("private.invalid", ablation.canonical(rows).decode())
        self.assertTrue(all(set(r["phases_ms"]) == {"retrieval"} for r in rows))

    def test_refusal_behavior_and_reason_are_scored_separately(self):
        row = sample(self.expired, answer("no draft", "no_draft"))
        result = ablation.score(row)
        self.assertTrue(result["correct_refusal"])
        self.assertFalse(result["refusal_reason_accuracy"])
        row["answer"] = answer("expired", "expired_evidence")
        self.assertTrue(ablation.score(row)["refusal_reason_accuracy"])

    def test_all_required_facts_forbidden_rules_and_extra_claims_matter(self):
        row = sample(self.answerable, answer(self.answerable["gold_answer"]))
        self.assertTrue(ablation.score(row)["answer_accuracy"])
        row["answer"]["answer"] += " 最早进入内存"
        self.assertFalse(ablation.score(row)["answer_accuracy"])
        row["answer"] = answer(self.answerable["gold_answer"])
        row["answer"]["claims"].append({"text": "unrelated invented answer", "evidence_ids": ["fixture"]})
        self.assertFalse(ablation.score(row)["answer_accuracy"])
        self.assertFalse(ablation.score(sample(self.answerable, answer("missing", "no_draft")))["answer_accuracy"])

    def test_zero_denominators_are_na_in_metrics_and_report(self):
        row = sample(self.answerable, answer(self.answerable["gold_answer"]))
        config = configuration([self.answerable], reviews=["off"])
        result = ablation.aggregate(config, [row])["groups"]["vector/off"]
        self.assertEqual(result["correct_refusal"], {"numerator": 0, "denominator": 0, "value": None})
        self.assertIsNone(result["refusal_reason_accuracy"]["value"])
        with self.temporary_run() as temporary:
            directory = Path(temporary)
            self.write_run(directory, config, [row])
            ablation.summarize(directory)
            self.assertIn("NA (0/0)", (directory / "report.md").read_text())

    def test_linear_interpolated_percentiles_match_known_values(self):
        self.assertIsNone(ablation.percentile([], .5))
        self.assertEqual(ablation.percentile([7.0], .95), 7.0)
        self.assertEqual(ablation.percentile([30.0, 0.0, 20.0, 10.0], .5), 15.0)
        self.assertAlmostEqual(ablation.percentile([30.0, 0.0, 20.0, 10.0], .95), 28.5)

    def test_duplicate_missing_and_unexpected_results_are_rejected(self):
        for altered in (self.rows + [self.rows[0]], self.rows[1:],
                        [dict(self.rows[0], repeat=99), *self.rows[1:]]):
            with self.subTest(length=len(altered)):
                with self.assertRaises(ValueError):
                    ablation.aggregate(self.config, altered)

    def test_question_draft_timing_status_and_pair_tampering_are_rejected(self):
        mutations = [
            lambda r: r[0]["question"].update(gold_answer="tampered"),
            lambda r: r[0]["draft"].update(answer="tampered"),
            lambda r: r[0].update(latency_ms=-1),
            lambda r: r[0].update(latency_ms=float("inf")),
            lambda r: r[0].update(latency_ms=r[0]["latency_ms"] + 1),
            lambda r: r[0].update(status="unexpected"),
            lambda r: r[0].update(answer=None),
        ]
        for mutate in mutations:
            rows = deepcopy(self.rows)
            mutate(rows)
            with self.subTest(mutation=mutate):
                with self.assertRaises(ValueError):
                    ablation.aggregate(self.config, rows)
        rows = deepcopy(self.rows)
        rows[0]["search"] = deepcopy(rows[0]["search"])
        rows[0]["search"]["strategy"] = "forged independent retrieval"
        with self.assertRaisesRegex(ValueError, "share upstream"):
            ablation.aggregate(self.config, rows)

    @staticmethod
    def write_run(directory, config, rows):
        ablation.write_json(directory / "config.json", config)
        (directory / "samples.jsonl").write_text("".join(ablation.canonical(r).decode() + "\n" for r in rows))

    def test_saved_samples_recalculate_identically_and_export_all_groups(self):
        with self.temporary_run() as temporary:
            directory = Path(temporary)
            self.write_run(directory, self.config, self.rows)
            first = ablation.summarize(directory)
            serialized = (directory / "metrics.json").read_bytes()
            second = ablation.summarize(directory)
            self.assertEqual(first, second)
            self.assertEqual(serialized, (directory / "metrics.json").read_bytes())
            self.assertEqual(first, json.loads(serialized))
            self.assertIn(ablation.OFFLINE_NOTICE, (directory / "report.md").read_text())
            with (directory / "summary.csv").open(newline="") as stream:
                records = list(csv.DictReader(stream))
            self.assertEqual({r["variant"] for r in records}, set(self.config["variants"]))
            self.assertTrue(all(r["p50_ms"] and r["p95_ms"] for r in records))
            self.assertEqual(ablation.main(["summarize", str(directory)]), 0)

    def test_loader_opens_only_frozen_development_sources_and_checks_counts(self):
        original = Path.read_bytes
        seen = []
        def guarded(path):
            self.assertTrue(path.resolve().is_relative_to(ablation.DATASET.resolve()), str(path))
            self.assertNotIn("holdout", path.name)
            seen.append(path)
            return original(path)
        with patch.object(Path, "read_bytes", new=guarded):
            dataset, questions, documents = ablation.load_development()
        self.assertEqual(len(questions), 30)
        self.assertTrue(all(q["split"] == "development" for q in questions))
        self.assertEqual(Counter(q["answerable"] for q in questions), {True: 17, False: 13})
        self.assertEqual(len(documents), 10)
        self.assertEqual(dataset["sha256"], self.dataset["sha256"])
        self.assertEqual(len(seen), 12)

    def test_holdout_cli_is_rejected_before_dataset_or_backend_access(self):
        stderr = StringIO()
        with patch.object(ablation, "load_development", side_effect=AssertionError("must not load")) as loader:
            with patch.object(Path, "read_bytes", side_effect=AssertionError("must not read files")):
                with redirect_stderr(stderr), self.assertRaises(SystemExit) as stopped:
                    ablation.main(["run", "--split", "holdout"])
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("invalid choice", stderr.getvalue())
        loader.assert_not_called()

    def test_loader_rejects_changed_source_hash_and_non_development_split(self):
        with self.temporary_run() as temporary:
            copied = Path(temporary) / "dataset"
            shutil.copytree(ablation.DATASET, copied)
            question_file = copied / "questions.jsonl"
            questions = deepcopy(self.questions)
            questions[0]["split"] = "holdout"
            question_file.write_text("".join(json.dumps(q, ensure_ascii=False) + "\n" for q in questions))
            with patch.object(ablation, "DATASET", copied):
                with self.assertRaisesRegex(ValueError, "development-only"):
                    ablation.load_development()
            question_file.write_bytes((ablation.DATASET / "questions.jsonl").read_bytes())
            source = copied / self.dataset["manifest"]["documents"][0]["path"]
            source.write_bytes(source.read_bytes() + b"\nchanged")
            with patch.object(ablation, "DATASET", copied):
                with self.assertRaisesRegex(ValueError, "Source hash mismatch"):
                    ablation.load_development()


if __name__ == "__main__":
    unittest.main()
