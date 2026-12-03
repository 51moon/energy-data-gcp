from datetime import date

import pytest
from fastapi.testclient import TestClient

from energy_pipeline import api, ingest

PAYLOAD = {
    "unix_seconds": [1795734000, 1795734900],
    "production_types": [
        {"name": "Solar", "data": [0, 0]},
        {"name": "Wind onshore", "data": [7761.4, 7423.8]},
        {"name": "Renewable share of load", "data": [30.3, 29.5]},
    ],
}


def test_to_table_long_format():
    table = ingest.to_table(PAYLOAD)
    assert table.num_rows == 6
    assert table.schema == ingest.SCHEMA


def test_to_table_rejects_length_mismatch():
    bad = {"unix_seconds": [1, 2], "production_types": [{"name": "Solar", "data": [1.0]}]}
    with pytest.raises(ValueError):
        ingest.to_table(bad)


def test_ingest_and_api(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    client = TestClient(api.app)
    assert client.get("/daily-summary").status_code == 503

    fetched = []
    def fake_fetch(day):
        fetched.append(day)
        shift = (day - date(2026, 11, 27)).days * 86400
        return {**PAYLOAD, "unix_seconds": [s + shift for s in PAYLOAD["unix_seconds"]]}

    monkeypatch.setattr(ingest, "fetch", fake_fetch)
    ingest.main(["2026-11-27"])
    ingest.main(["2026-11-27", "2026-11-28"])  # 27th already there
    assert fetched == [date(2026, 11, 27), date(2026, 11, 28)]

    summary = client.get("/daily-summary").json()
    wind = next(r for r in summary if r["production_type"] == "Wind onshore")
    assert wind["day"] == "2026-11-27"
    assert wind["gwh"] == pytest.approx((7761.4 + 7423.8) * 0.25 / 1000, abs=0.01)
    assert client.get("/renewable-share").json()[0]["pct"] == 29.9

    data = client.get("/dashboard-data").json()
    assert data["days"] == ["2026-11-27", "2026-11-28"]
    assert [g["name"] for g in data["groups"]] == list(api.GROUPS)
    assert data["groups"][0]["values"][0] == wind["gwh"]
    assert data["renewable_share"] == [29.9, 29.9]
    cors = client.get("/dashboard-data", headers={"Origin": "https://example.github.io"})
    assert cors.headers["access-control-allow-origin"] == "*"
