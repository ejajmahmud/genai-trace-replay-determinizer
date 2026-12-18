"""CLI entrypoint for genai-trace-replay-determinizer."""
import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .core import ReplayMatcher, TraceReplayError, build_replay_cassette


def _demo_traces() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    run_a = [
        {
            "kind": "llm",
            "request": {"model": "gemini-2.5", "seed": 111, "timestamp": "2026-12-18T01:00:00Z", "messages": [{"role": "user", "content": "status?"}]},
            "response": {"text": "all clear", "request_id": "req-001", "latency_ms": 210},
        },
        {
            "kind": "tool",
            "request": {"tool": "fetch_user", "args": {"id": 42, "fields": ["email"]}, "trace_id": "11111111-1111-1111-1111-111111111111"},
            "response": {"email": "dev@example.com", "created_at": "2026-12-18T01:00:01Z"},
        },
    ]
    run_b = [
        {
            "kind": "llm",
            "request": {"messages": [{"content": "status?", "role": "user"}], "model": "gemini-2.5", "seed": 999, "timestamp": "2026-12-18T09:55:12Z"},
            "response": {"latency_ms": 480, "request_id": "req-999", "text": "all clear"},
        },
        {
            "kind": "tool",
            "request": {"args": {"fields": ["email"], "id": 42}, "tool": "fetch_user", "trace_id": "22222222-2222-2222-2222-222222222222"},
            "response": {"created_at": "2026-12-18T09:55:13Z", "email": "dev@example.com"},
        },
    ]
    return run_a, run_b


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="genai-trace-replay-determinizer", description="Normalize LLM/tool trace logs into deterministic SHA-256 cassettes.")
    parser.add_argument("--demo", action="store_true", help="Compile two noisy trace runs and verify identical SHA-256 cassettes")
    parser.add_argument("--input", type=str, help="Path to JSON {trace: [...], cassette_id?: 'name'}")
    parser.add_argument("--strict", action="store_true", help="Verify sequential replay in strict mode")
    args = parser.parse_args(argv)

    if args.demo:
        run_a, run_b = _demo_traces()
        cas_a = build_replay_cassette(run_a, cassette_id="demo-a")
        cas_b = build_replay_cassette(run_b, cassette_id="demo-b")
        matcher = ReplayMatcher(cas_a, strict=True)
        replayed = [matcher.replay(s["kind"], s["request"]) for s in run_b]
        print(json.dumps({
            "demo": True,
            "digests_match": cas_a.cassette_digest == cas_b.cassette_digest,
            "cassette_digest": cas_a.cassette_digest,
            "replayed_count": len(replayed),
            "cassette": cas_a.to_dict(),
        }, indent=2))
        return 0

    if not args.input:
        parser.error("Provide --input <file.json> or --demo")

    try:
        data = json.loads(Path(args.input).read_text(encoding="utf-8"))
        spans = data["trace"] if isinstance(data, dict) else data
        cid = str(data.get("cassette_id", "default")) if isinstance(data, dict) else "default"
        cas = build_replay_cassette(spans, cassette_id=cid)
        if args.strict:
            matcher = ReplayMatcher(cas, strict=True)
            for sp in spans:
                matcher.replay(sp.get("kind", "llm"), sp["request"])
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError, TraceReplayError) as exc:
        print(json.dumps({"error": str(exc)}, indent=2), file=sys.stderr)
        return 1

    print(json.dumps(cas.to_dict(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
