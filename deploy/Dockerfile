# App-Container für srv-main (Importer + Web), GOAL.md Abschnitt 2, Phase 4.
# Build-Kontext ist die Repository-Wurzel (siehe deploy/docker-compose.yml und .dockerignore).
#
# Basisimage ohne torch. Der Server hat kein AVX: Falls torch später gebraucht wird, ausschließlich
# aus dem CPU-Index installieren (uv add torch --index https://download.pytorch.org/whl/cpu),
# nie aus PyPI.
FROM python:3.12-slim-bookworm

# uv in derselben Hauptversion wie auf dem Notebook (uv.lock wird exakt eingehalten)
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /uvx /usr/local/bin/

ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH

# Texterkennung für PDFs ohne lesbaren Text (01.12.2026, importer/texterkennung.py); deutsche Sprachdaten, nutzt AVX nur, wenn vorhanden
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-deu \
 && rm -rf /var/lib/apt/lists/*

# Gleiche uid/gid wie der Server-Benutzer andreas, damit Dateien unter /srv/ausschreibungen ihm gehören.
RUN groupadd --gid 1000 app \
 && useradd --uid 1000 --gid 1000 --create-home app \
 && mkdir -p /app /daten \
 && chown app:app /app /daten

WORKDIR /app

# Erst die Abhängigkeiten (eigene Cache-Schicht), dann der Code.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY ausschreibungen ./ausschreibungen
COPY config ./config
# Golden-Sets für den täglichen Validierungslauf (Phase 7); die übrigen Tests bleiben draußen.
COPY tests/golden ./tests/golden
RUN uv sync --frozen --no-dev

USER app
EXPOSE 8000

CMD ["uvicorn", "ausschreibungen.web.app:app", "--host", "0.0.0.0", "--port", "8000"]
