# MVP Vision

Minimal local web application. This guide explains how to run it on another machine.

## Requirements

- Git
- Python 3.11 or newer
- pip and venv

## Run from a fresh clone

```bash
git clone https://github.com/AmiraliFirouzi/mvp-vision.git
cd mvp-vision

python -m venv .venv
```

Activate the virtual environment:

```powershell
# Windows (PowerShell)
.venv\Scripts\Activate.ps1
```

```bash
# macOS / Linux
source .venv/bin/activate
```

Install dependencies and run the app:

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install --no-build-isolation --no-deps -e .

# Optional: create a local environment file
# Linux / macOS:
cp .env.example .env
# Windows (PowerShell):
# Copy-Item .env.example .env

python -m streamlit run app.py
```

Open the URL shown in the terminal (usually `http://localhost:8501`).

## API (optional)

The Streamlit dashboard stays a local testing tool; the same analysis pipeline is also exposed through FastAPI (`api.py`). Set `FRAUDGUARD_INTERNAL_API_TOKEN` in `.env` (or the environment) to enable the internal routes, then run:

```bash
python -m uvicorn api:app --host 127.0.0.1 --port 8000

# Public upload: returns only {status, message_fa, analysis_id}
curl -F "file=@samples/01_pharmacy_clean.jpg" -F "declared_total=250001" http://127.0.0.1:8000/v1/analyses
curl http://127.0.0.1:8000/v1/analyses/<analysis_id>/public

# Internal routes (Bearer token): full stored report, stored source document, and team reviews
curl -H "Authorization: Bearer <token>" http://127.0.0.1:8000/internal/v1/analyses/<analysis_id>
curl -H "Authorization: Bearer <token>" http://127.0.0.1:8000/internal/v1/analyses/<analysis_id>/document
curl -X POST -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
  -d '{"reviewer_id":"rev-1","document_verdict":"INCONCLUSIVE","fraud_verdict":"UNKNOWN"}' \
  http://127.0.0.1:8000/internal/v1/analyses/<analysis_id>/reviews
```

## Tests (optional)

```bash
python -m pip install pytest ruff
python -m pytest -q
python -m ruff check .
```
