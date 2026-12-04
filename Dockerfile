# syntax=docker/dockerfile:1.7

ARG DEPENDENCIES_IMAGE=dependencies
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu

FROM python:3.12-slim AS dependencies

ARG TORCH_INDEX_URL

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN groupadd --system --gid 10001 app && \
    useradd --system --uid 10001 --gid app --create-home app

COPY pyproject.toml ./

RUN --mount=type=cache,target=/root/.cache/pip \
    python -c 'import os, subprocess, sys, tomllib; project = tomllib.load(open("pyproject.toml", "rb"))["project"]; subprocess.check_call([sys.executable, "-m", "pip", "install", "--index-url", os.environ["TORCH_INDEX_URL"], "torch>=2.1"]); subprocess.check_call([sys.executable, "-m", "pip", "install", *project["dependencies"], *project["optional-dependencies"]["worker"]])'

FROM ${DEPENDENCIES_IMAGE} AS runtime

ENV PYTHONPATH=/app/src

WORKDIR /app

# the dependencies image is reused while the dependency lists stand, so its copy of this
# file may be older than the checkout: the package is installed from the current one
COPY pyproject.toml README.md ./
COPY src ./src
COPY manage.py ./

RUN --mount=type=cache,target=/root/.cache/pip \
    python -m pip install --no-deps . && \
    DEBUG=false \
    SECRET_KEY=build-only-secret-key-not-used-at-runtime \
    ALLOWED_HOSTS=localhost \
    python manage.py collectstatic --noinput && \
    DEBUG=false \
    SECRET_KEY=build-only-secret-key-not-used-at-runtime \
    ALLOWED_HOSTS=localhost \
    python manage.py check --tag nlp && \
    mkdir -p /app/media /app/models && \
    chown -R app:app /app

USER app

EXPOSE 8000

CMD ["gunicorn", "almonium_studio.config.wsgi:application", "--bind=0.0.0.0:8000", "--workers=2", "--timeout=120"]
