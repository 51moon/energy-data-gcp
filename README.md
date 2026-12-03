# energy-data-gcp

A small project for trying out Google Cloud: German power generation data is fetched daily
and stored in Cloud Storage, an API on Cloud Run serves it, and a dashboard on GitHub Pages
shows it.

```mermaid
flowchart LR
    scheduler(["⏰ Cloud Scheduler<br/>daily"])
    api[("🌐 Energy-Charts API")]
    job["⚙️ Cloud Run Job<br/><i>ingest.py</i>"]
    gcs[("🗄️ Cloud Storage<br/>Parquet per day")]
    svc["🚀 Cloud Run service<br/><i>FastAPI + DuckDB</i>"]
    pages["📊 GitHub Pages<br/>dashboard"]

    scheduler -. triggers .-> job
    api -- fetch --> job
    job -- write --> gcs
    gcs -- read --> svc
    pages -- "fetch /dashboard-data" --> svc

    classDef ext fill:#fff4e0,stroke:#e8a33d,color:#333
    classDef gcp fill:#e8f0fe,stroke:#4285f4,color:#333
    classDef web fill:#e6f4ea,stroke:#34a853,color:#333
    class api ext
    class scheduler,job,gcs,svc gcp
    class pages web
```

- [ingest.py](src/energy_pipeline/ingest.py) fetches one day and writes `public_power/YYYY-MM-DD.parquet`
- [api.py](src/energy_pipeline/api.py) reads all days and answers `/dashboard-data`,
  `/daily-summary` and `/renewable-share`
- [docs/index.html](docs/index.html) is the dashboard: a static page that fetches
  `/dashboard-data` from the Cloud Run service in the browser, so it is up to date as soon as
  the morning job has run. No build step and no GitHub workflow needed.

`DATA_ROOT` decides where the data lives: `./data` locally, `gs://<bucket>` in the cloud.

## Local

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
python -m energy_pipeline.ingest 2026-11-01 2026-11-28
uvicorn energy_pipeline.api:app --reload   # → http://127.0.0.1:8000/docs
python -m http.server 8001 -d docs          # → http://127.0.0.1:8001/?api=http://127.0.0.1:8000
```

## Google Cloud

```bash
PROJECT=energy-data-gcp
REGION=us-central1
BUCKET=energy-data-gcp-121747251604

gcloud config set project $PROJECT
gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com cloudscheduler.googleapis.com

# 1. Bucket
gcloud storage buckets create gs://$BUCKET --location $REGION

# 2. Ingest as a Cloud Run job (built from the Dockerfile by Cloud Build)
gcloud run jobs deploy ingest --source . --region $REGION \
  --command python --args=-m,energy_pipeline.ingest \
  --set-env-vars DATA_ROOT=gs://$BUCKET
gcloud run jobs execute ingest --region $REGION --wait

# 3. API as a Cloud Run service (prints its URL)
gcloud run deploy energy-api --source . --region $REGION \
  --set-env-vars DATA_ROOT=gs://$BUCKET --allow-unauthenticated

# 4. Run the job every morning at 06:00
SA=$(gcloud projects describe $PROJECT --format='value(projectNumber)')-compute@developer.gserviceaccount.com
gcloud scheduler jobs create http ingest-daily --location $REGION \
  --schedule "0 6 * * *" --time-zone Europe/Berlin --http-method POST \
  --uri "https://run.googleapis.com/v2/projects/$PROJECT/locations/$REGION/jobs/ingest:run" \
  --oauth-service-account-email $SA
```

Both Cloud Run resources run as the default compute service account. If it lacks access to
the bucket, grant it: `gcloud storage buckets add-iam-policy-binding gs://$BUCKET
--member serviceAccount:$SA --role roles/storage.objectAdmin`.

For a backfill, start the job with arguments:
`gcloud run jobs execute ingest --region $REGION --args=-m,energy_pipeline.ingest,2026-11-01,2026-11-28`

Tidy up afterwards: `gcloud run services delete energy-api`, `gcloud run jobs delete ingest`,
`gcloud scheduler jobs delete ingest-daily`, `gcloud storage rm -r gs://$BUCKET` (each with `--region`/`--location $REGION` where needed).

## Dashboard on GitHub Pages

1. Put the service URL from step 3 into `API` in [docs/index.html](docs/index.html).
2. On GitHub: Settings → Pages → Source *Deploy from a branch*, branch `main`, folder `/docs`.
3. After a minute the dashboard is at `https://<user>.github.io/energy-data-gcp/`.

## Data source & licence

Data: [Energy-Charts](https://energy-charts.info) by Fraunhofer ISE, licensed CC BY 4.0.
