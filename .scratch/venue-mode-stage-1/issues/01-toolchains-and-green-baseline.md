# 01: Toolchains and a green baseline

Spec: [venue mode, stage 1](../../venue-mode/spec.md)

**What to build:** a workspace where every later ticket can build and test its work: the native preview engine builds, the existing test suite passes, the Manager's Python dependencies are installed and pinned, `rustc` can target WebAssembly, and ESP-IDF 5.5.6 can build the firmware.

**Blocked by:** None (can start immediately).

**Status:** ready-for-agent

- [ ] `rustc` installed (stable), with the `wasm32-unknown-unknown` target
- [ ] The native engine builds and the full existing test suite passes
- [ ] Starlette, uvicorn, httpx (for the test client) and esptool pinned in the Python requirements and installed
- [ ] ESP-IDF 5.5.6 installed for the ESP32-C3, and the current firmware builds with `idf.py build`
- [ ] A short note in the ticket's Comments records how each tool was installed and how to activate ESP-IDF in a fresh shell, so later tickets can repeat it
- [ ] If ESP-IDF can't be installed here, record why in Comments and continue: later firmware tickets then stop at host tests (they say so)
