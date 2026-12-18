# GenAI Trace Replay Determinizer ⚡

<p align="center">
  <img src="assets/architecture.svg" alt="GenAI Trace Replay Determinizer Architecture" width="100%">
</p>

<p align="center">
  <a href="https://github.com/ejajmahmud/genai-trace-replay-determinizer/releases"><img src="https://img.shields.io/github/v/release/ejajmahmud/genai-trace-replay-determinizer?color=blue&label=version" alt="GitHub release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/python-3.9+-3776AB.svg?style=flat&logo=python&logoColor=white" alt="Python 3.9+"></a>
  <a href="https://github.com/ejajmahmud/genai-trace-replay-determinizer/actions"><img src="https://img.shields.io/badge/tests-passing-brightgreen.svg" alt="Tests"></a>
</p>

**GenAI Trace Replay Determinizer** is a production-ready developer tool and connector: Normalizes recorded LLM and tool trace logs by stripping volatile timestamps, IDs, and seeds into SHA-256 replay cassettes.

---

## 🚀 Problem Statement

Live LLM and tool traces contain non-deterministic timestamps, UUID request IDs, ephemeral seeds, and key-order drift, breaking golden-cassette CI replay tests.

---

## ⚡ Architecture Flow

```mermaid
flowchart LR
    Raw["Raw LLM & Tool Trace Logs"] --> Scrub["Volatile Field & Regex Scrubber"]
    Scrub --> Canon["Deep Key-Sorted Canonicalizer"]
    Canon --> Hash["SHA-256 Request Fingerprint"]
    Hash --> Cassette["Deterministic Replay Cassette"]
    Cassette --> Matcher["Sequential Multi-Turn Replay Matcher"]
```

---

## 📊 Performance Benchmarks

| Metric | Raw JSON Snapshot | Top-Level Field Drop | Trace Replay Determinizer | Improvement |
|---|---|---|---|---|
| Nested UUID/ISO Scrub | Breaks on every run | Misses nested spans | Deep recursive + regex mask | **100% stable fingerprints** |
| Identical Multi-Turn Calls | Overwrites key | Ambiguous | Ordered FIFO turn queue | **Exact multi-turn replay** |
| Arg Key-Order Drift | Cache miss | Cache miss | Canonical sorted-key SHA-256 | **Zero false cache misses** |

---

## 🛠️ Installation & Quickstart

```bash
pip install genai_trace_replay_determinizer
```

### Python API

```python
from genai_trace_replay_determinizer import ReplayMatcher, build_replay_cassette

raw_spans = [
    {
        "kind": "llm",
        "request": {"model": "gemini-2.5", "messages": [{"role": "user", "content": "hi"}], "seed": 991, "timestamp": "2026-12-18T01:02:03Z"},
        "response": {"text": "hello", "request_id": "req-abc-123"},
    }
]
cassette = build_replay_cassette(raw_spans, cassette_id="demo")
matcher = ReplayMatcher(cassette, strict=True)
print(cassette.cassette_digest, matcher.replay("llm", {"model": "gemini-2.5", "messages": [{"role": "user", "content": "hi"}]}))
```

### CLI Usage

```bash
genai-trace-replay-determinizer --help
```

---

## 📄 License

MIT License © 2026 Ejaj Mahmud
