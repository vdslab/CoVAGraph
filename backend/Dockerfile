FROM python:3.12.16-slim-bookworm

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

# pip prefers IPv6 only when .env asks for it (PREFER_IPV6_GAI_CONF), as the
# running container does; on networks with broken IPv6 the baked-in file
# made every build time out on PyPI.
ARG PREFER_IPV6=
ARG APP_GIT_COMMIT=
ARG APP_GIT_TAG=
ARG APP_GIT_DESCRIBE=
ENV APP_GIT_COMMIT=${APP_GIT_COMMIT} \
    APP_GIT_TAG=${APP_GIT_TAG} \
    APP_GIT_DESCRIBE=${APP_GIT_DESCRIBE}
COPY backend/gai.conf /tmp/gai.conf
RUN if [ -n "$PREFER_IPV6" ]; then cp /tmp/gai.conf /etc/gai.conf; fi
COPY backend/requirements.lock .
RUN pip install --no-cache-dir --require-hashes -r requirements.lock

COPY common common
COPY backend .
COPY .git* /tmp/.git-meta/
RUN python -c "import json; from pathlib import Path; from app.core import app_version; info = app_version.current() or app_version._read_git_dir(Path('/tmp/.git-meta')) or app_version._read_archive_info(); Path('/app/.app_version.json').write_text(json.dumps(info), encoding='utf-8') if info else None" \
    && rm -rf /tmp/.git-meta

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000 --timeout-keep-alive ${KEEP_ALIVE_TIMEOUT:-300}"]
