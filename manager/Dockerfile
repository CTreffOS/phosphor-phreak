# syntax=docker/dockerfile:1
# Built from the repository root by compose.yaml.

# The browser preview's engine: firmware/engine.rs for wasm32-unknown-unknown,
# built by the same script, with the same flags, as the native library.
FROM rust:1-slim AS engine
RUN rustup target add wasm32-unknown-unknown
WORKDIR /src
COPY firmware/engine.rs firmware/
COPY editor/build-engine.sh editor/
RUN sh editor/build-engine.sh /src/engine.wasm --target wasm32-unknown-unknown

FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/editor

WORKDIR /app
COPY manager/requirements.txt manager/
RUN pip install --no-cache-dir -r manager/requirements.txt

# Shared show data, stand names, branding and fonts.
COPY editor/show.py editor/plan.py editor/presets.py editor/stand_name.py editor/phosphor-phreak.svg editor/
COPY editor/fonts editor/fonts
COPY manager/*.py manager/
COPY manager/static manager/static
COPY --from=engine /src/engine.wasm manager/static/engine.wasm

# A fixed UID, so the fleet key file on the VPS can be owned by it (mode 0600).
# A fresh named volume takes /data's owner from the image.
RUN useradd --system --uid 10001 --no-create-home manager \
    && mkdir /data && chown manager:manager /data
USER manager

EXPOSE 8000
CMD ["uvicorn", "--factory", "manager.app:create_app", \
     "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
