"""Зведення JSONL telemetry: python eval/analyze_logs.py var/chekscan.jsonl"""
from __future__ import annotations
import argparse, json, math, statistics
from collections import Counter
from pathlib import Path


def percentile(values, p):
    if not values: return None
    values = sorted(values)
    return round(values[min(len(values)-1, math.ceil(p*len(values))-1)], 3)


def analyze(path: Path):
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try: rows.append(json.loads(line))
        except json.JSONDecodeError: continue
    llm = [x for x in rows if x.get("event") == "llm_call"]
    lat = [float(x["latency_s"]) for x in llm if x.get("latency_s") is not None]
    errors = Counter(x.get("kind", "unknown") for x in rows if x.get("ok") is False)
    cache = [x for x in rows if x.get("event") == "cache_lookup"]
    retries = Counter(str(x.get("attempt", 1)) for x in llm)
    costs = [float(x.get("cost_usd", 0)) for x in llm if x.get("ok")]
    out = {
        "events": len(rows), "llm_calls": len(llm), "llm_latency_s": {
            "count": len(lat), "p50": percentile(lat, .50), "p95": percentile(lat, .95), "p99": percentile(lat, .99)},
        "failures_by_kind": dict(errors), "llm_attempt_distribution": dict(retries),
        "cache": {"lookups": len(cache), "hits": sum(bool(x.get("cache_hit")) for x in cache)},
        "cost_usd": round(sum(costs), 6), "tokens_in": sum(int(x.get("tokens_in", 0)) for x in llm),
        "tokens_out": sum(int(x.get("tokens_out", 0)) for x in llm),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return out

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("path", type=Path); args = ap.parse_args()
    analyze(args.path)
