"""Generate signed aggregates independently of the companion CSV parser, in local ASGI only."""
import argparse
import hashlib
import json
import os
import platform
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in ("apps/api/src", "packages/contracts/python"):
    sys.path.insert(0, str(ROOT / folder))


def rows(start):
    for i in range(start, start + 100):
        for day in range(1, 26):
            for currency, base in (("EUR", 11), ("USD", 21)):
                tenths = base + (30 if i % 100 == 0 and day == 25 else 0)
                for amount in (f"{tenths // 10}.{tenths % 10}", "-0.1"):
                    yield dict(service=f"svc{i:05}", date=f"2024-02-{day:02}", amount=amount,
                               currency=currency, estimated=i % 5 == 0)


def digest(report):
    encoded = json.dumps(report, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def run(size):
    import resource  # Linux or macOS peak RSS, only needed for the benchmark.
    # No HTTP listener, no cloud credentials or remote infrastructure.
    os.environ.update(APP_ENVIRONMENT="test", ALLOW_LOCAL_IDENTITY="true", STORAGE_BACKEND="sqlite",
                      AWS_EC2_METADATA_DISABLED="true", RATE_LIMIT_REQUESTS="1000")
    from fastapi.testclient import TestClient
    from aws_friendly_counsellor.main import app
    from aws_friendly_counsellor.services.finops import Batch, summarize

    start = time.perf_counter()
    calls = []

    def checked_rows():
        with TestClient(app) as client:
            for offset in range(0, size, 100):
                payload = {"version": "awsfc.cost.v1", "rows": list(rows(offset))}
                tick = time.perf_counter()
                response = client.post("/api/v1/finops/reconcile", json=payload,
                                       headers={"X-Debug-Subject": "benchmark"})
                calls.append(time.perf_counter() - tick)
                response.raise_for_status()
                batch = Batch.model_validate(payload)
                if response.json() != summarize(batch.rows).model_dump():
                    raise RuntimeError(f"ASGI response differs at offset {offset}")
                yield from batch.rows

    report = summarize(checked_rows()).model_dump()
    elapsed = time.perf_counter() - start
    sha = digest(report)
    expected = json.loads((ROOT / "examples/scale-digests.json").read_text())[str(size)]
    if sha != expected:
        raise RuntimeError("Cross-runtime report mismatch")
    return dict(python=platform.python_version(), platform=sys.platform, services=size,
                aggregates=size * 100, requests=len(calls), rows_per_request=10000,
                asgi_ms=round(sum(calls) * 1000), total_ms=round(elapsed * 1000),
                peak_process_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                // (1024 if sys.platform == "darwin" else 1), report_sha256=sha)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("services", type=int, choices=[100, 1000, 10000], nargs="?", default=10000)
    print(json.dumps(run(parser.parse_args().services), indent=2))
