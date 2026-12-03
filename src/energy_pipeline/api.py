"""Small FastAPI service that queries the Parquet files with DuckDB.

The dashboard (docs/index.html, on GitHub Pages) reads /dashboard-data from here.

Run locally:  uvicorn energy_pipeline.api:app --reload   # API docs at /docs
"""

import duckdb
import pyarrow as pa
import pyarrow.fs as pafs
import pyarrow.parquet as pq
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from energy_pipeline.ingest import data_dir

app = FastAPI(title="Energy data API")
# Public, read-only data: any page (e.g. GitHub Pages) may fetch it from the browser.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"])

DAY = "CAST(timestamp AT TIME ZONE 'Europe/Berlin' AS DATE)"

# Production types folded into eight groups for the dashboard. Order = stacking order.
GROUPS: dict[str, list[str]] = {
    "Wind": ["Wind onshore", "Wind offshore"],
    "Solar": ["Solar"],
    "Hydro": ["Hydro Run-of-River", "Hydro water reservoir", "Hydro pumped storage"],
    "Biomass": ["Biomass"],
    "Fossil gas": ["Fossil gas", "Fossil coal-derived gas"],
    "Other": ["Waste", "Fossil oil", "Others", "Geothermal"],
    "Hard coal": ["Fossil hard coal"],
    "Lignite": ["Fossil brown coal / lignite"],
}


def query(sql: str) -> list[dict]:
    """Run SQL against all days, available as table `public_power`."""
    fs, path = data_dir()
    selector = pafs.FileSelector(path, allow_not_found=True)
    files = sorted(f.path for f in fs.get_file_info(selector) if f.path.endswith(".parquet"))
    if not files:
        raise HTTPException(status_code=503, detail="no data ingested yet")
    table = pa.concat_tables(pq.read_table(f, filesystem=fs) for f in files)
    con = duckdb.connect()
    con.register("public_power", table)
    cur = con.execute(sql)
    names = [c[0] for c in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/dashboard-data")
def dashboard_data() -> dict:
    """Everything the dashboard needs: GWh per group and day, load, renewable share."""
    group_of = {t: g for g, types in GROUPS.items() for t in types} | {"Load": "Load"}
    by_day: dict[str, dict[str, float]] = {}
    for r in daily_summary():
        group = group_of.get(r["production_type"])
        if group:
            day = by_day.setdefault(r["day"].isoformat(), {})
            day[group] = round(day.get(group, 0) + r["gwh"], 2)
    share = {r["day"].isoformat(): r["pct"] for r in renewable_share()}
    days = sorted(by_day)
    return {
        "days": days,
        "groups": [{"name": g, "values": [by_day[d].get(g) for d in days]} for g in GROUPS],
        "load": [by_day[d].get("Load") for d in days],
        "renewable_share": [share.get(d) for d in days],
    }


@app.get("/daily-summary")
def daily_summary() -> list[dict]:
    """Daily energy per production type in GWh (15-min MW values * 0.25 h / 1000)."""
    return query(f"""
        SELECT {DAY} AS day, production_type, ROUND(SUM(value) * 0.25 / 1000, 2) AS gwh
        FROM public_power
        WHERE production_type NOT LIKE '%share%'
        GROUP BY ALL ORDER BY day, gwh DESC
    """)


@app.get("/renewable-share")
def renewable_share() -> list[dict]:
    """Daily mean renewable share of load in percent."""
    return query(f"""
        SELECT {DAY} AS day, ROUND(AVG(value), 1) AS pct
        FROM public_power
        WHERE production_type = 'Renewable share of load'
        GROUP BY ALL ORDER BY day
    """)
