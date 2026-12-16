FROM python:3.12.16-slim-bookworm

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

# requirements-gpu.lock adds nx-cugraph (CUDA 12); docker-compose.gpu.yml
# selects it. The default build is the CPU-only image (ADR 0059).
ARG REQUIREMENTS_LOCK=requirements.lock
COPY networkx-api/${REQUIREMENTS_LOCK} requirements.lock
RUN pip install --no-cache-dir --require-hashes -r requirements.lock

COPY common common
COPY networkx-api .

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001", "--timeout-keep-alive", "60"]
