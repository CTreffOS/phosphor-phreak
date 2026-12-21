# syntax=docker/dockerfile:1
# Built from the repository root by GitHub Actions, or locally with
# `docker build -f manager/Dockerfile -t phosphor-manager .`.

# The browser preview's engine: firmware/engine.rs for wasm32-unknown-unknown,
# built by the same script, with the same flags, as the native library.
# Pinned, and reused below for the firmware, so both get the same compiler.
FROM rust:1.100.1-slim AS engine
RUN rustup target add wasm32-unknown-unknown
WORKDIR /src
COPY firmware/engine.rs firmware/clock.rs firmware/connectivity.rs firmware/playback.rs \
     firmware/build-engine.sh firmware/Cargo.toml firmware/Cargo.lock firmware/
RUN sh firmware/build-engine.sh /src/engine.wasm --target wasm32-unknown-unknown
RUN sh firmware/build-engine.sh

# The standard (unsigned) build for the Manager's USB setup. Signed release
# images are built by .github/workflows/firmware.yml (keep both on the same ESP-IDF).
FROM espressif/idf:v5.5.6 AS firmware
ENV RUSTUP_HOME=/usr/local/rustup CARGO_HOME=/usr/local/cargo
ENV PATH=/usr/local/cargo/bin:$PATH
COPY --from=engine /usr/local/rustup /usr/local/rustup
COPY --from=engine /usr/local/cargo /usr/local/cargo
RUN rustup target add riscv32imc-unknown-none-elf
# A release tag's version (without "v"); empty keeps firmware/CMakeLists.txt's.
ARG FIRMWARE_VERSION=
WORKDIR /src
COPY manager/stand_name.py manager/
COPY firmware/CMakeLists.txt firmware/engine.rs firmware/clock.rs firmware/connectivity.rs firmware/playback.rs \
     firmware/Cargo.toml firmware/Cargo.lock firmware/partitions.csv \
     firmware/provision.py firmware/sdkconfig.defaults firmware/web_bundle.py firmware/
COPY firmware/main firmware/main
RUN bash -c '. /opt/esp/idf/export.sh && \
    idf.py -C firmware -DIDF_TARGET=esp32c3 \
        ${FIRMWARE_VERSION:+-DPROJECT_VER=$FIRMWARE_VERSION} build && \
    python -m firmware.web_bundle firmware/build /usb'

FROM node:24-slim AS frontend
WORKDIR /src/manager/frontend
COPY manager/frontend/package.json manager/frontend/pnpm-lock.yaml ./
RUN corepack enable pnpm && pnpm install --frozen-lockfile --ignore-scripts
COPY manager/frontend/ ./
RUN pnpm test && pnpm run build

FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    UV_PYTHON_DOWNLOADS=never uv sync --locked --no-default-groups --no-cache
ENV PATH="/app/.venv/bin:$PATH"

COPY manager/phosphor-phreak.svg manager/
COPY manager/fonts manager/fonts
COPY manager/*.py manager/
COPY --from=frontend /src/manager/static/ui/ manager/static/ui/
COPY --from=engine /src/engine.wasm manager/static/engine.wasm
COPY --from=engine /src/firmware/libphosphor.so firmware/libphosphor.so
COPY --from=firmware /usb/ manager/static/usb/
COPY --from=frontend /src/manager/frontend/node_modules/esptool-js/bundle.js manager/static/usb/esptool.js
COPY --from=frontend /src/manager/frontend/node_modules/esptool-js/LICENSE manager/static/usb/ESPLICENSE

# A fixed UID, so the fleet key file on the VPS can be owned by it (mode 0600).
# A fresh named volume takes /data's owner from the image.
RUN useradd --system --uid 10001 --no-create-home manager \
    && mkdir /data && chown manager:manager /data
USER manager

EXPOSE 8000
CMD ["uvicorn", "--factory", "manager.app:create_app", \
     "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
