# syntax=docker/dockerfile:1
# Built from the repository root by compose.yaml.
# Ticket 09 adds a first stage here that compiles firmware/engine.rs to
# wasm32-unknown-unknown; this stage then copies only engine.wasm from it.

FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/editor \
    MANAGER_DATABASE=/data/manager.sqlite3 \
    MANAGER_FLEET_KEY=/run/secrets/fleet_key

WORKDIR /app
COPY manager/requirements.txt manager/
RUN pip install --no-cache-dir -r manager/requirements.txt

# The Manager reuses the editor's show encoding; nothing else from the editor.
COPY editor/show.py editor/plan.py editor/
COPY manager/*.py manager/

# A fixed UID, so the fleet key file on the VPS can be owned by it (mode 0600).
# A fresh named volume takes /data's owner from the image.
RUN useradd --system --uid 10001 --no-create-home manager \
    && mkdir /data && chown manager:manager /data
USER manager

EXPOSE 8000
CMD ["uvicorn", "--factory", "manager.app:create_app", \
     "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
