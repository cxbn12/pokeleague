# PokéLeague API: FastAPI app, recommender and CLI scripts, with the bundled PokeAPI snapshot.
# Build context is the repo root, so data/, seasons/ and opponents/ sit next to backend/ as in a clone.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /repo/backend

# dependencies first, for layer caching
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt

COPY backend/app ./app
COPY backend/scripts ./scripts
COPY data/snapshot.sqlite data/manifest.json data/classifications.yaml /repo/data/
COPY seasons /repo/seasons
COPY opponents /repo/opponents
COPY season1-team.json /repo/

# run as an unprivileged user; the snapshot is read-only at runtime
RUN useradd --create-home --uid 10001 app
USER app

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=2)"
# the API; the benchmark passes its own command (docker run ... python -m scripts.bench_season)
# --proxy-headers: behind nginx the client address comes from X-Forwarded-For, which the per-client
# league-run limit needs; which proxies to trust is set by FORWARDED_ALLOW_IPS (compose)
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
