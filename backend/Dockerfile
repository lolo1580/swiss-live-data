# syntax=docker/dockerfile:1

# ---------- builder : dépendances installées dans un préfixe isolé ----------
FROM python:3.12-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /build

COPY pyproject.toml ./
COPY app ./app
RUN pip install --prefix=/install .

# ---------- tester : image de test, jamais déployée ----------
FROM python:3.12-slim AS tester

ENV PYTHONPATH=/srv \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY --from=builder /install /usr/local

WORKDIR /srv
COPY pyproject.toml ./
COPY app ./app
COPY tests ./tests

RUN pip install --no-cache-dir \
    pytest==8.3.4 \
    pytest-asyncio==0.25.0 \
    ruff==0.8.4 \
    mypy==1.14.0 \
    types-redis==4.6.0.20241004

CMD ["pytest"]

# ---------- runtime : image finale, non-root ----------
FROM python:3.12-slim AS runtime

ENV PYTHONPATH=/srv \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin app

COPY --from=builder /install /usr/local

WORKDIR /srv
COPY --chown=app:app app ./app

USER app
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=2).status == 200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
