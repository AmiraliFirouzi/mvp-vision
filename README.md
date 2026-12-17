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

## Tests (optional)

```bash
python -m pip install pytest ruff
python -m pytest -q
python -m ruff check .
```
