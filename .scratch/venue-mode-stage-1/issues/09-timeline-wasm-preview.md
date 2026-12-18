# 09: Timeline tab with the wasm preview

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Manager web app: Timeline, engine; Manager deploy).

**What to build:** the operator edits the cue sequence and plays, pauses and scrubs it with a preview on the room plan, rendered in the browser by `engine.rs` compiled to WebAssembly from PP01 the server builds; the Draft/Live switch shows what's being edited or what plays now.

**Blocked by:** 06 (Manager container and deploy), 08 (Room tab).

**Status:** ready-for-agent

- [ ] Dockerfile gains a Rust stage compiling the engine to `wasm32-unknown-unknown` with the same flags as the native build; the Python image copies only the wasm; no wasm in Git (a local build script for development)
- [ ] Preview endpoint: draft in, PP01 out via `show.image(preview=True)`; JavaScript never encodes shows
- [ ] Cue strip and editor (Solid/Fade/Pulse, duration, travel, width, two colours); each colour has the native RGB picker, a white slider 0–100 % and the hex shown; the RGBW fourth byte preserved
- [ ] Play/pause/scrub with the preview on the room plan
- [ ] Draft/Live switch: Live renders the current **release** at the current Manager time
- [ ] Test-client test for the preview endpoint; preview checked by hand in a browser against the native renderer
