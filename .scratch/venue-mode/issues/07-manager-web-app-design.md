# Manager web app design

Type: grilling
Status: open
Blocked by: 03

## Question

How is the **Manager** web UI built for stage 1? Decide the frontend stack and build, how `firmware/engine.rs` is compiled to WebAssembly for the preview (one rendering code path with the stands), how the room plan and timeline from `editor/workbench.py` and `room_map.py` are ported, and how the 40C3 style guide, bundled fonts and `editor/studio.css` palette carry over. Must the Manager also work without internet access (e.g. no CDN assets)? Which stage-1 screens are needed: room plan, timeline, preview, stand assignment, Identify, Review release?

Stands are shown by **stand number** (MAC only in details, "renumbered" flagged), and **places** carry an editable **place name**; see [Manager server design](03-manager-server-design.md).
