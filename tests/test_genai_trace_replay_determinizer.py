"""Unit tests for genai-trace-replay-determinizer."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from genai_trace_replay_determinizer import (
    ReplayMatcher,
    TraceReplayError,
    build_replay_cassette,
    canonical_request_digest,
    scrub_volatile_data,
)
from genai_trace_replay_determinizer.cli import main as cli_main


class TestGenaiTraceReplayDeterminizer(unittest.TestCase):
    def test_noisy_runs_produce_identical_cassette_digest(self) -> None:
        t1 = [
            {
                "kind": "llm",
                "request": {"model": "g-1", "seed": 1, "timestamp": "2026-12-18T00:00:00Z", "prompt": "hi"},
                "response": {"text": "ok", "request_id": "r-1", "latency_ms": 100},
            }
        ]
        t2 = [
            {
                "kind": "llm",
                "request": {"prompt": "hi", "model": "g-1", "seed": 888, "timestamp": "2026-12-18T22:11:00Z"},
                "response": {"latency_ms": 950, "request_id": "r-9", "text": "ok"},
            }
        ]
        c1 = build_replay_cassette(t1, cassette_id="a")
        c2 = build_replay_cassette(t2, cassette_id="b")
        self.assertEqual(c1.cassette_digest, c2.cassette_digest)
        self.assertEqual(c1.entries[0].fingerprint, c2.entries[0].fingerprint)

    def test_scrubs_inline_uuid_and_iso_timestamps(self) -> None:
        scrubbed = scrub_volatile_data({"msg": "job 123e4567-e89b-12d3-a456-426614174000 at 2026-12-18T02:34:50Z", "seed": 7})
        self.assertNotIn("seed", scrubbed)
        self.assertEqual(scrubbed["msg"], "job <UUID> at <TIMESTAMP>")

    def test_multi_turn_identical_requests_replay_in_order(self) -> None:
        spans = [
            {"kind": "tool", "request": {"tool": "poll"}, "response": {"state": "pending"}},
            {"kind": "tool", "request": {"tool": "poll"}, "response": {"state": "ready"}},
        ]
        cas = build_replay_cassette(spans)
        matcher = ReplayMatcher(cas, strict=True)
        self.assertEqual(matcher.replay("tool", {"tool": "poll"}), {"state": "pending"})
        self.assertEqual(matcher.replay("tool", {"tool": "poll"}), {"state": "ready"})
        self.assertEqual(matcher.report().hits, 2)
        with self.assertRaises(TraceReplayError):
            matcher.replay("tool", {"tool": "poll"})

    def test_lenient_mode_returns_none_on_miss_and_key_order_invariant(self) -> None:
        d1, _ = canonical_request_digest("tool", {"b": 2, "a": 1})
        d2, _ = canonical_request_digest("tool", {"a": 1, "b": 2})
        self.assertEqual(d1, d2)
        cas = build_replay_cassette([{"kind": "tool", "request": {"a": 1}, "response": {"ok": True}}])
        matcher = ReplayMatcher(cas, strict=False)
        self.assertIsNone(matcher.replay("tool", {"a": 2}))
        self.assertEqual(matcher.report().misses, 1)

    def test_invalid_span_raises(self) -> None:
        with self.assertRaises(TraceReplayError):
            build_replay_cassette([{"kind": "llm"}])

    def test_cli_demo_and_input_file(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["--demo"])
        self.assertEqual(rc, 0)
        parsed = json.loads(buf.getvalue())
        self.assertTrue(parsed["digests_match"])
        self.assertEqual(parsed["replayed_count"], 2)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "trace.json"
            p.write_text(
                json.dumps({"trace": [{"kind": "llm", "request": {"p": "hi"}, "response": {"text": "yo"}}]}),
                encoding="utf-8",
            )
            out = io.StringIO()
            with redirect_stdout(out):
                rc2 = cli_main(["--input", str(p), "--strict"])
            self.assertEqual(rc2, 0)
            self.assertEqual(json.loads(out.getvalue())["entry_count"], 1)
