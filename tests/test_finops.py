import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aws_friendly_counsellor.main import app
from aws_friendly_counsellor.services.finops import Batch, summarize
from aws_friendly_counsellor.services.ledger import ingest

folder = Path(__file__).resolve().parents[1] / "examples"
batch = Batch.model_validate_json((folder / "costs.json").read_bytes())
expected = json.loads((folder / "report.json").read_text())
route = "/api/v1/finops/reconcile"
client = TestClient(app)


def test_contract():
    response = client.post(route, json=batch.model_dump())
    assert response.status_code == 200 and response.json() == expected
    euro, usd, estimate = expected["groups"]
    assert euro["net"] == "0.000000000001" and euro["projection"] is None
    assert (usd["charges"], usd["credits"], usd["net"], usd["projection"]) == ("15", "-0.1", "14.9", "54.0125")
    assert len(usd["anomalies"]) == 1 and usd["anomalies"][0]["prior_seven_total"] == "7.7"
    assert estimate["estimated"] and estimate["projection"] is None


@pytest.mark.parametrize("change", [dict(date="2025-02-29"), dict(amount=0.1), dict(amount="1e3"),
                                    dict(currency="US"), dict(service=" "), dict(account="x"),
                                    dict(estimated="false"), dict(amount="0.0000000000001")])
def test_bad_row(change):
    payload = batch.model_dump()
    payload["rows"][0].update(change)
    assert client.post(route, json=payload).status_code == 422


def test_gaps_and_negative():
    group = summarize(batch.rows[1:8]).groups[0]
    assert group.projection is None and not group.anomalies
    row = batch.rows[0].model_copy(update={"amount": "-1"})
    assert summarize([row]).groups[0].projection == "-29"


def test_idempotent_concurrent_append(tmp_path):
    path = tmp_path / "ledger.db"
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: ingest(path, "a", batch), range(16)))
    assert sum(r["inserted"] for r in results) == 1
    assert all(r["report"] == expected for r in results)
    reverse = batch.model_copy(update={"rows": batch.rows[::-1]})
    assert not ingest(path, "a", reverse)["inserted"]
    other = batch.model_copy(update={"rows": batch.rows[:1]})
    for key, data in [("a", other), ("b", batch), (" ", batch)]:
        with pytest.raises(ValueError):
            ingest(path, key, data)
    assert ingest(path, "b", other)["report"]["groups"][1]["net"] == "16"
