# ADR 0077: Rendering and presentation ownership

- Status: Proposed
- Date: 2026-12-19
- Related: [ADR 0063](0063-raster-codec-ownership.md), [ADR 0075](0075-cartesian-grid-geometry-ownership.md), [consolidation plan](../coordination/v1-release/consolidation-plan.md), [Moirai #848](https://github.com/ryancinsight/Moirai/issues/848), [Hephaestus #640](https://github.com/ryancinsight/hephaestus/issues/640)
- Supersedes, on acceptance: the ownership sections of Moirai ADRs 0049, 0052, 0055, 0056, 0061, 0063, 0066, 0068, 0073, 0076 and 0078, and the DOM part of Moirai ADR 0007

## Decision

Each layer of drawing a picture on screen has one owner.

| Layer | Owner | Not owned by |
| --- | --- | --- |
| Color values, blending, colormaps, plot views and their SVG and raster backends | Iris | Gaia, Métis, CFDrs, Kwavers, RITK |
| Mesh geometry, marching cubes, normals and the CPU mesh rasteriser (`Frame`, `RenderView`, lighting) | Gaia | RITK, Electra, Kwavers |
| GPU devices, render and compute pipelines, surfaces, presenting, and browser WebGPU acquisition and loss recovery | Hephaestus | Moirai, Métis, RITK, Kwavers |
| Windows, webviews, menus, tray, dialogs, clipboard, accessibility bridges, browser DOM and canvas presentation | Métis | Moirai, RITK, Electra |
| Scheduling, executors, the reactor, timers, net, QUIC, transport, process, filesystem, single-instance | Moirai | Métis |
| Image codecs, including PNG | Consus | Métis, Moirai, RITK |

Domain shaders, such as RITK's volume ray casting or Kwavers' beamforming,
stay with their domain and run through Hephaestus pipelines.

Moirai exposes a UI-thread hook, `moirai-executor::local::{WakeSignal,
LocalExecutor}`, so a window's native event loop runs Moirai tasks without a
second runtime. Wakers signal the UI thread; the UI thread does not drive
Moirai's reactor. This follows Moirai ADR 0067: a completion port can't be
waited on together with a Win32 message queue, and one driver thread polls.
Browser bindings have one owner per Web API rather than one owner of all
`web-sys`: Moirai keeps the scheduling APIs, Métis the DOM and canvas,
Hephaestus WebGPU. Moirai exports its listener guard so callback lifetime
code exists once.

## Why

The Moirai ADRs put windows and webviews in Moirai to keep one owner of the
FFI and callback code, keep it out of `metis-ui-lang` and domain crates, and
avoid a second async runtime. Métis meets the first two and the hook meets
the third. None needs the owner to be Moirai. Today the split costs every
`moirai-runtime` user on Windows a non-optional accesskit and Win32 UI build,
leaves Métis and RITK polling at 250 ms and 16 ms, and has let RITK copy
Métis's macOS window (529 lines) and write 3,148 lines of raw wgpu render
code because Hephaestus has no render API.

## Rollout

The order and versions are in the consolidation plan's waves 1 and 3. In
short: Moirai-executor and Moirai-pal add the hook and listener exports as
patches; Métis 0.7.0 takes the code; Hephaestus adds the render and present
seam; the next Moirai minor cohort deletes the moved code from `moirai-pal`,
and Métis and every member on `moirai-runtime` take their minors in the same
pin train, since the executor's dependency on `moirai-pal` makes the
deletion a stack-wide line move. Nothing is yanked.

## Qualification

- Windows: tasks keep running inside menu, sizing and file-dialog modal loops;
  idle CPU with no work is zero wakeups beyond the 30 second bound.
- Apple: tasks run during live resize and menu tracking.
- Browser: the `canvas_recovery` WebDriver gate passes on the Hephaestus
  device path.
- No `moirai-pal` window, webview or DOM module remains, and no raw wgpu
  render pipeline exists outside Hephaestus.
