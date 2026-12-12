# PokéLeague backend: FastAPI app, recommender and CLI scripts.
# The repo's data/, seasons/ and opponents/ are copied next to backend/ so paths match a clone.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /repo/backend

# dependencies first, for layer caching
COPY backend/pyproject.toml ./
RUN pip install "fastapi>=0.115" "uvicorn[standard]>=0.30" "pydantic>=2.7" "pyyaml>=6.0"

COPY backend/app ./app
COPY backend/scripts ./scripts
COPY data/snapshot.sqlite data/manifest.json data/classifications.yaml /repo/data/
COPY seasons /repo/seasons
COPY opponents /repo/opponents
COPY season1-team.json /repo/

EXPOSE 8000
# the API; the benchmark passes its own command (docker run ... python -m scripts.bench_season)
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
