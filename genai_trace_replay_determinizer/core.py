"""Core volatile-field scrubber, SHA-256 fingerprinter, and deterministic replay matcher."""
import copy
import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Tuple


class TraceReplayError(ValueError):
    """Raised when trace spans are malformed or strict replay encounters a cache miss."""


DEFAULT_VOLATILE_KEYS: FrozenSet[str] = frozenset({
    "timestamp",
    "created_at",
    "updated_at",
    "started_at",
    "ended_at",
    "latency_ms",
    "duration_ms",
    "request_id",
    "trace_id",
    "span_id",
    "parent_span_id",
    "x_request_id",
    "x-request-id",
    "seed",
    "nonce",
    "system_fingerprint",
    "run_id",
})

UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
ISO_TS_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})\b")


@dataclass(frozen=True)
class CassetteEntry:
    """Single canonicalized LLM or tool interaction stored in a replay cassette."""

    fingerprint: str
    kind: str
    occurrence: int
    canonical_request: Any
    canonical_response: Any

    def to_dict(self) -> Dict[str, Any]:
        return {
            "fingerprint": self.fingerprint,
            "kind": self.kind,
            "occurrence": self.occurrence,
            "canonical_request": self.canonical_request,
            "canonical_response": self.canonical_response,
        }


@dataclass(frozen=True)
class ReplayCassette:
    """Deterministic collection of scrubbed request/response entries."""

    cassette_id: str
    cassette_digest: str
    entry_count: int
    entries: Tuple[CassetteEntry, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "cassette_id": self.cassette_id,
            "cassette_digest": self.cassette_digest,
            "entry_count": self.entry_count,
            "entries": [e.to_dict() for e in self.entries],
        }


@dataclass(frozen=True)
class ReplayReport:
    """Audit summary of replay hits and misses."""

    total_queries: int
    hits: int
    misses: int
    hit_rate: float


def _scrub_string(val: str) -> str:
    val = UUID_RE.sub("<UUID>", val)
    val = ISO_TS_RE.sub("<TIMESTAMP>", val)
    return val


def scrub_volatile_data(
    obj: Any,
    volatile_keys: FrozenSet[str] = DEFAULT_VOLATILE_KEYS,
    mask_inline_patterns: bool = True,
) -> Any:
    """Recursively strip volatile metadata keys and mask inline UUID/ISO timestamps."""
    if isinstance(obj, dict):
        cleaned: Dict[str, Any] = {}
        for k in sorted(obj.keys(), key=lambda x: str(x)):
            if str(k).lower() in volatile_keys:
                continue
            cleaned[str(k)] = scrub_volatile_data(obj[k], volatile_keys=volatile_keys, mask_inline_patterns=mask_inline_patterns)
        return cleaned
    if isinstance(obj, list):
        return [scrub_volatile_data(x, volatile_keys=volatile_keys, mask_inline_patterns=mask_inline_patterns) for x in obj]
    if isinstance(obj, tuple):
        return [scrub_volatile_data(x, volatile_keys=volatile_keys, mask_inline_patterns=mask_inline_patterns) for x in obj]
    if isinstance(obj, str) and mask_inline_patterns:
        return _scrub_string(obj)
    return obj


def canonical_request_digest(
    kind: str,
    request_payload: Any,
    volatile_keys: FrozenSet[str] = DEFAULT_VOLATILE_KEYS,
) -> Tuple[str, Any]:
    """Return (sha256_hex_digest, scrubbed_canonical_payload) for a request."""
    scrubbed = scrub_volatile_data(request_payload, volatile_keys=volatile_keys)
    blob = json.dumps({"kind": str(kind), "request": scrubbed}, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    digest = hashlib.sha256(blob.encode("utf-8")).hexdigest()
    return digest, scrubbed


def build_replay_cassette(
    spans: Sequence[Dict[str, Any]],
    cassette_id: str = "default",
    volatile_keys: FrozenSet[str] = DEFAULT_VOLATILE_KEYS,
) -> ReplayCassette:
    """Normalize a trace log sequence into a deterministic SHA-256 ReplayCassette."""
    if not isinstance(spans, Sequence) or isinstance(spans, (str, bytes)):
        raise TraceReplayError("spans must be a sequence of span dicts")

    counts: Dict[str, int] = {}
    entries: List[CassetteEntry] = []
    for idx, span in enumerate(spans):
        if not isinstance(span, dict) or "request" not in span or "response" not in span:
            raise TraceReplayError(f"span at index {idx} must be a dict with 'request' and 'response'")
        kind = str(span.get("kind", "llm"))
        fp, canon_req = canonical_request_digest(kind, span["request"], volatile_keys=volatile_keys)
        occ = counts.get(fp, 0)
        counts[fp] = occ + 1
        canon_resp = scrub_volatile_data(span["response"], volatile_keys=volatile_keys)
        entries.append(
            CassetteEntry(
                fingerprint=fp,
                kind=kind,
                occurrence=occ,
                canonical_request=canon_req,
                canonical_response=canon_resp,
            )
        )

    cassette_blob = json.dumps([e.to_dict() for e in entries], sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    cassette_digest = hashlib.sha256(cassette_blob.encode("utf-8")).hexdigest()
    return ReplayCassette(
        cassette_id=cassette_id,
        cassette_digest=cassette_digest,
        entry_count=len(entries),
        entries=tuple(entries),
    )


class ReplayMatcher:
    """Deterministic FIFO replay matcher backed by a compiled ReplayCassette."""

    def __init__(
        self,
        cassette: ReplayCassette,
        strict: bool = True,
        volatile_keys: FrozenSet[str] = DEFAULT_VOLATILE_KEYS,
    ) -> None:
        self.cassette = cassette
        self.strict = strict
        self.volatile_keys = volatile_keys
        self._queues: Dict[str, List[Any]] = {}
        for entry in cassette.entries:
            self._queues.setdefault(entry.fingerprint, []).append(copy.deepcopy(entry.canonical_response))
        self._cursor: Dict[str, int] = {}
        self.hits = 0
        self.misses = 0

    def replay(self, kind: str, request_payload: Any) -> Optional[Any]:
        """Look up the next deterministic response for (kind, request_payload)."""
        fp, _ = canonical_request_digest(kind, request_payload, volatile_keys=self.volatile_keys)
        queue = self._queues.get(fp)
        pos = self._cursor.get(fp, 0)
        if queue is None or pos >= len(queue):
            self.misses += 1
            if self.strict:
                raise TraceReplayError(f"strict replay miss for kind='{kind}' fingerprint='{fp[:12]}' occ={pos}")
            return None
        self._cursor[fp] = pos + 1
        self.hits += 1
        return copy.deepcopy(queue[pos])

    def report(self) -> ReplayReport:
        total = self.hits + self.misses
        rate = 1.0 if total == 0 else round(self.hits / float(total), 6)
        return ReplayReport(total_queries=total, hits=self.hits, misses=self.misses, hit_rate=rate)
