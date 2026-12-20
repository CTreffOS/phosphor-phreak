# syntax=docker/dockerfile:1
# Built from the repository root by GitHub Actions, or locally with
# `docker build -f manager/Dockerfile -t phosphor-manager .`.

# The browser preview's engine: firmware/engine.rs for wasm32-unknown-unknown,
# built by the same script, with the same flags, as the native library.
# Pinned, and reused below for the firmware, so both get the same compiler.
FROM rust:1.100.1-slim AS engine
RUN rustup target add wasm32-unknown-unknown
WORKDIR /src
COPY firmware/engine.rs firmware/
COPY editor/build-engine.sh editor/
RUN sh editor/build-engine.sh /src/engine.wasm --target wasm32-unknown-unknown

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
COPY editor/stand_name.py editor/
COPY firmware/CMakeLists.txt firmware/engine.rs firmware/partitions.csv \
     firmware/provision.py firmware/sdkconfig.defaults firmware/web_bundle.py firmware/
COPY firmware/main firmware/main
RUN bash -c '. /opt/esp/idf/export.sh && \
    idf.py -C firmware -DIDF_TARGET=esp32c3 \
        ${FIRMWARE_VERSION:+-DPROJECT_VER=$FIRMWARE_VERSION} build && \
    python -m firmware.web_bundle firmware/build /usb'

FROM node:24-slim AS usb-serial
WORKDIR /usb
RUN npm pack esptool-js@0.7.1 --ignore-scripts \
    && tar -xzf esptool-js-0.7.1.tgz package/bundle.js package/LICENSE \
    && mv package/bundle.js esptool.js && mv package/LICENSE ESPLICENSE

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
COPY --from=firmware /usb/ manager/static/usb/
COPY --from=usb-serial /usb/esptool.js /usb/ESPLICENSE manager/static/usb/

# A fixed UID, so the fleet key file on the VPS can be owned by it (mode 0600).
# A fresh named volume takes /data's owner from the image.
RUN useradd --system --uid 10001 --no-create-home manager \
    && mkdir /data && chown manager:manager /data
USER manager

EXPOSE 8000
CMD ["uvicorn", "--factory", "manager.app:create_app", \
     "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
