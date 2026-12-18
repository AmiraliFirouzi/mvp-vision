# MVP Vision

Minimal local web application. This guide explains how to run it on another machine.

## Documentation

- [docs/DEVELOPER_GUIDE.md](docs/DEVELOPER_GUIDE.md) — canonical developer guide: data flow, layer-by-layer behavior, all filters/detectors (main fusion vs auxiliary), thresholds, limitations, schemas, API/dashboard, env vars, testing and remaining backlog.
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — architecture overview and project structure.
- [docs/PROGRESS.md](docs/PROGRESS.md) and [docs/HANDOFF.md](docs/HANDOFF.md) — implementation status, manual test results and session handoff.
- [docs/DECISIONS.md](docs/DECISIONS.md) — ADR log (ADR-050..086 cover the zero-training architecture, API, DocTamper plugin, UI, decision/evidence-lineage consolidation, extraction-only VLM-A with role-specific mock replay, bbox/crop, conditional crop re-read, auxiliary detector FOUND/ERROR semantics, the VLM-B A/B typography pass with padded/conservative crop re-read safeguards, and async SQLite-backed jobs/concurrency/role failover; ADR-087..094 cover metadata/line-consistency/offline evaluation and pause design; ADR-095..098 cover the standalone classical/no-VLM edition).
- [docs/PENDING_FIXES.md](docs/PENDING_FIXES.md) — historical pre-zero-training plan (superseded; kept for reference only).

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


## Classical / no-VLM edition (offline, no `.env` or API key)

A separate, fully offline classical edition lives alongside the VLM app and needs no `.env`, API key, network or VLM configuration. It runs layers 0-2 (image quality/archive pHash, metadata, classical pixel ELA/SRM/Erasure fusion with auxiliary diagnostic detectors and DocTamper off) plus the VLM/OCR-free `L2_LINE_CONSISTENCY` candidate analysis. **It does not read document content**: totals, dates, national-ID validity, role swaps and text changes cannot be verified; outputs are conservative classical screening only and never declare a document healthy. Medium candidates (`L2_LINE_CONSISTENCY`, `L1_EDIT_HISTORY`, auxiliary detectors) are uncalibrated and never strong evidence; valid HIGH/CRITICAL classical findings only suggest human review. There is no ground-truth accuracy claim.

```bash
# Standalone classical dashboard (no .env / VLM key required)
.\.venv\Scripts\python.exe -m streamlit run app_no_vlm.py

# Standalone classical API (synchronous; docs off by default)
.\.venv\Scripts\python.exe -m uvicorn api_no_vlm:app --host 127.0.0.1 --port 8001
curl -F "file=@samples/01_pharmacy_clean.jpg" http://127.0.0.1:8001/v1/offline-analyses
curl http://127.0.0.1:8001/v1/offline-analyses/<analysis_id>/public
curl http://127.0.0.1:8001/health
```

The public response contains only `{status, message_fa, analysis_id}` with fixed safe conservative messages; internal report access is disabled unless `OfflineSettings(internal_api_token=...)` is passed explicitly via `create_offline_app`. `api_no_vlm.py` and `app_no_vlm.py` never import the VLM pipeline/clients/config; isolation is covered by AST and subprocess tests. The VLM dashboard (`app.py`, `api.py`) remains unchanged.

## Optional: DocTamper/DTD plugin

An optional, **disabled-by-default** auxiliary detector can run the pre-trained DTD/DocTamper text-tampering localization model in an isolated environment (no torch dependency is added to the main app). It was evaluated on the demo samples and the real Persian test photo and showed weak/negative results (domain shift, false positives and high CPU time), so it stays off by default (see `docs/PROGRESS.md` and ADR-077).

To evaluate it later:

1. Download the model code/weights separately (e.g. from the public DocTamper release / HF Space `Askhedi/dtd-document-tampering`; verify the dataset/model license before commercial use) into a folder with `models/` and `checkpoints/` (`dtd_doctamper.pth`, `swin_imagenet.pt`, `vph_imagenet.pt`, `qt_table.pk`).
2. Create a separate Python environment (Python 3.11) with `torch==2.0.1`, `torchvision==0.15.2`, `numpy==1.26.4`, `Pillow==10.0.0`, `opencv-python-headless==4.8.1.78`, `efficientnet-pytorch==0.7.1`, `jpeglib` (and optionally `timm`, `segmentation-models-pytorch`, `albumentations`, `lmdb`; the worker provides inference shims if they are absent).
3. Run the diagnostic script with the main environment:

```bash
.venv\Scripts\python.exe scripts\evaluate_doctamper.py \
  --model-dir C:\path\to\dtd_runtime \
  --worker-python C:\path\to\isolated_env\Scripts\python.exe \
  samples\01_pharmacy_clean.jpg
```

4. To enable inside the pipeline set in `.env`: `FRAUDGUARD_DOCTAMPER_ENABLED=true`, `FRAUDGUARD_DOCTAMPER_MODEL_DIR=...`, `FRAUDGUARD_DOCTAMPER_WORKER_PYTHON=...` (optional `FRAUDGUARD_DOCTAMPER_WORKER_SCRIPT`, timeout 180s). Any missing model/worker/format/error just marks the evidence `NOT_APPLICABLE` and never breaks the main analysis.

## Tests (optional)

```bash
python -m pip install pytest ruff
python -m pytest -q
python -m ruff check .
```
