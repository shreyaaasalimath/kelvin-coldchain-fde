# syntax=docker/dockerfile:1.7
FROM python:3.13-slim AS build
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.13-slim
# Patch OS packages at build time (base image lags security updates).
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
RUN useradd --uid 10001 --create-home kelvin
WORKDIR /app
COPY --from=build /install /usr/local
COPY backend/ /app/backend/
COPY tenants/ /app/tenants/
COPY mock_enterprise/ /app/mock_enterprise/
COPY docs/reports/ /app/docs/reports/
# Bake the trained models into the immutable image so ECS/k8s deployments never run without them
# (model version = image version). Synthetic training data is generated, used and deleted in this layer.
RUN cd /app/backend && python scripts/generate_data.py --out /tmp/gen >/dev/null \
 && KELVIN_DATA_DIR=/tmp/gen python -m kelvin.ml.train >/dev/null && rm -rf /tmp/gen
# Writable dirs for generated data and models, owned by the runtime user so named volumes inherit it.
RUN mkdir -p /app/data/drop /app/backend/models && chown -R 10001:10001 /app/data /app/backend/models /app/docs/reports
# The runtime never installs packages: remove pip (and its vendored urllib3/msgpack) to shrink the attack surface.
RUN python -m pip uninstall -y pip
WORKDIR /app/backend
USER 10001
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/health/live')"
CMD ["uvicorn", "kelvin.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--proxy-headers"]
