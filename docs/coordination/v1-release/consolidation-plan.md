# Shared-component consolidation plan

Status: planning baseline, written 2026-12-19 from every member's default branch that day. It sits under [roadmap.md](roadmap.md): each step below names the roadmap patch it lands in, and the new patches it adds are listed in [Roadmap changes](#roadmap-changes). Rendering and presentation ownership is recorded in [ADR 0077](../../adr/0077-rendering-and-presentation-ownership.md), accepted on 2026-12-20.

## What this plan settles

- **Kwavers and CFDrs move onto Gaia** for grids, bounds, meshes, marching cubes and normals, and onto the other owners for everything else they copy: Leto for small geometry and sampling, Horae for time stepping, Athena for Krylov and preconditioners, Hermes for SIMD and CPU detection, Iris for colors and plots, Hephaestus for GPU, Métis for UI. Kwavers issue #1928 and CFDrs issue #829 track them.
- **Every shared component has one owner**, listed in [The ownership map](#the-ownership-map) with the copies that move onto it.
- **Owners fill their gaps first.** Thirty-nine things the consumers need are missing in the owner today, numbered under [wave 1](#wave-1-owners-fill-their-gaps); two of them ship in wave 0. They land before any consumer that needs them moves, so no consumer keeps a local copy as a workaround.
- **One provider cohort.** Every member moves to one Aequitas, Eunomia and Leto line before the consumer moves, so no lockfile carries two copies of a shared type.
- **Releases go bottom-up**, with no yanks, in the order in [Release order](#release-order).
- **Windows and webviews go to Métis**, as Moirai issue #848 proposes. Moirai's design notes don't change that answer, but they change how the reactor hook works: Moirai's wakers signal the UI thread, rather than the UI thread driving Moirai's reactor. See [Moirai and Métis](#moirai-and-métis).

## Moirai and Métis

The split holds: Métis owns windows, webviews, menus, tray, dialogs, clipboard, accessibility bridges and browser DOM and canvas presentation; Moirai keeps scheduling, executors, the reactor, net, QUIC, timers, transport, process, filesystem and single-instance; Hephaestus owns browser WebGPU device acquisition and loss recovery.

Each Moirai ADR argues for one owner of the FFI and callback code, for keeping it out of `metis-ui-lang` and domain crates, or against a second async runtime. Métis meets the first two, and the hook below meets the third. None argues that the owner must be Moirai.

| ADR | Its argument for Moirai | Under the split |
| --- | --- | --- |
| Moirai 0007 browser event loop | Single-thread handles, owned closures, bounded inputs | Scheduling (`WebReactor`, `spawn_local`, `WebTimer`, `WebAnimationFrame`, WebSocket, HTTP) stays. DOM moves. Moirai exports its RAII listener guard and `javascript_error` so the closure-lifetime code isn't copied. Browser bindings become one owner per Web API, not one owner of all `web-sys`. |
| Moirai 0049 Win32 provider | A GUI toolkit would duplicate the scheduler; Win32 in every consumer duplicates unsafe code | The first is answered by the hook. The second argues for exactly one Métis crate owning Win32 and for deleting RITK's copied macOS host. |
| Moirai 0052, 0076, 0078 WebView2 | Keep window, callbacks and message pump in Atlas infrastructure | Métis is Atlas infrastructure. The pump and its `webview2-com`, `windows-core`, `png` and `serde_json` dependencies move with the host. |
| Moirai 0055, 0056 canvas and input | Importing `web-sys` in Métis duplicates binding ownership | Holds per Web API, see 0007. CSS affine geometry moves unchanged. |
| Moirai 0061, 0063 browser WebGPU | wgpu doesn't belong in the PAL because Hephaestus owns devices | Supports moving `gpu_canvas` and `gpu_device_loss` straight to Hephaestus (hephaestus #640), not through Métis. Re-run the `canvas_recovery` WebDriver gate, since the upload path changes from `copyExternalImageToTexture` to `write_texture`. |
| Moirai 0066 Windows accessibility | The bridge belongs at the host boundary | `metis-platform` is that boundary. Its queue plus `PostMessageW` wake is the model for the hook. |
| Moirai 0067 AFD on IOCP | Says nothing about windows | Changes the hook: a completion port can't be waited on by `MsgWaitForMultipleObjects`, and one driver thread polls. So the UI thread can't wait on the reactor and its message queue together. The reactor stays on its own thread and wakers post to the UI thread. |
| Moirai 0068, 0073 Apple host | Ownership assertion only | `moirai-webview` depends on no Moirai crate, so it is a pure move. |
| Métis 0008, 0015, 0024, 0036, 0040, 0041 | Describe Moirai as provider by delegation | `NativeSurfaceDriver::wait_events` and `run_application_loop` become where Métis consumes the hook. |

**The hook**, in `moirai-executor::local`, has no FFI:

```rust
pub trait WakeSignal: Send + Sync + 'static { fn signal(&self); } // cheap, idempotent, non-blocking
pub struct LocalExecutor { /* !Send, built on the UI thread */ }
impl LocalExecutor {
    pub fn new(signal: Arc<dyn WakeSignal>, capacity: NonZeroUsize) -> Self;
    pub fn spawn<F: Future<Output = ()> + 'static>(&self, f: F) -> io::Result<LocalTaskHandle>;
    pub fn run_ready(&self, budget: NonZeroUsize) -> io::Result<RunOutcome>;
    pub fn has_ready(&self) -> bool;
}
pub struct RunOutcome { pub ran: usize, pub more_ready: bool }
```

`signal()` fires only when the ready set goes from empty to non-empty, so one native message covers a batch. `LocalTaskHandle` stays in `moirai-pal` (`src/local_task.rs`, today wasm and test only), is built on native targets too, and `moirai-executor::local` re-exports it, so wasm and native share one handle. It can't move into `moirai-executor`, because `moirai-executor` depends on `moirai-pal` and pal's wasm code uses the handle. Métis implements `WakeSignal` per platform: a message-only HWND posting `WM_APP + 0x38` on Win32 (its window procedure calls `run_ready`, so tasks keep running inside menu, sizing and dialog modal loops); a version-0 `CFRunLoopSource` in `kCFRunLoopCommonModes` on AppKit and UIKit; `EventLoopProxy::send_event` under winit. `wait_events` keeps its 30 second bound and returns early on a signal.

The hook also removes slow polling: Métis ticks every 250 ms today (`metis-app/src/frontend/native.rs:26`, `webview.rs:23`) and RITK's viewer every 16 ms (`native_session.rs:83`).

**Corrections to Moirai #848.** The `moirai-runtime` facade (in the `moirai/` directory) doesn't depend on `moirai-pal` directly; `moirai-executor` and `moirai-async` do. The window code has no reactor coupling today (`wait_events` waits on no handles, `window/native.rs:358`). `moirai-webview` was never published, so nothing needs yanking. The issue's table misses `windows/startup.rs` and the root `window_event.rs` and `window_accessibility.rs`. On Windows, `accesskit` and `accesskit_windows` are non-optional `moirai-pal` dependencies, so every crate on `moirai-runtime` compiles them today; the move removes that build cost from the whole stack.

## The ownership map

This extends roadmap decision 10. An owner gap is something the owner lacks today; the [owner patches](#wave-1-owners-fill-their-gaps) add it before consumers move.

### Geometry, grids and meshes: Gaia

| Component | Owner path | Copies that move onto it | Owner gap |
| --- | --- | --- | --- |
| Cartesian grids | `gaia_cartesian::Grid<T, D, P>`, `UniformGrid<D>`, `OrthonormalGridFrame` | Kwavers `kwavers-grid::Grid` (465 LOC; 3,726 direct `nx`/`dx`/`origin` field reads across 810 importing files), `coordinates.rs` (435), Cartesian topology and adapter, `scan_conversion::CartesianGrid`, `ViscoacousticGrid`, `cbs::GridSpec`; CFDrs `StructuredGrid2D` (455, about 269 references), `Grid2D` spacing, the coordinate math in `StaggeredGrid2D` | Cylindrical and axisymmetric grid; `UniformGrid::cell_range(&Aabb)` with the plane snap; an integer `IndexBox` |
| Grid spacing | `gaia_cartesian::AxisSpacing`, built on `aequitas::GridSpacing` | Coeus `GridSpacing3` (188, added Dec 17), RITK `Spacing<D>`, Iris `SampleSpacing` | `AxisSpacing` doesn't wrap Aequitas `GridSpacing` yet. Leto-ops `Spacing3` can't depend on Gaia, so it takes Aequitas `GridSpacing` directly |
| Bounding boxes | `gaia::domain::geometry::Aabb<T>` | Kwavers `Bounds` (139, 57 refs), `tetrahedral::BoundingBox` (40 refs); CFDrs `bounding_box() -> [T; 4]` ×4, `Geometry::bounding_box` (0 impls), validation `bounds`; Electra `Bounds3` | none |
| Implicit domains | new trait over Gaia primitives (contains, normal, signed distance) | Kwavers `GeometricDomain` rectangular and spherical (824) | Missing |
| Meshes and topology | `IndexedMesh<T>`, tetrahedral builder, `HalfEdgeMesh`, `ElementConnectivity`, `ElementLayout`, `application/quality` | Kwavers `TetrahedralMesh` (840, 167 refs; keep only the boundary-label mapping); CFDrs `cfd-core/geometry/mesh` (916, only `ElementType` used, which mirrors `ElementLayout`), `BifurcationMesh` (90); Electra `FacetMesh` | 2-D finite-volume face-geometry builder for CFDrs `Face<T>` (311) |
| 2-D polylines | Gaia | CFDrs `polyline_length` ×2, `segment_intersection` ×2 | Public 2-D polyline with exact-predicate segment intersection (Gaia's `orient2d` is private) |
| Marching cubes | `gaia::domain::geometry::isosurface::marching_cubes::<S, R>` | Kwavers `IsosurfaceExtractor` (380); RITK `ritk-filter` `marching_cubes.rs` and `mc_tables.rs` (600) | none (Gaia #392) |
| Normals and smoothing | `IndexedMesh::recompute_normals_weighted`, `indexed/smooth.rs`, `normal::triangle_cross` | Kwavers BEM `triangle_area_normal`; RITK `ritk-vtk` normals and smooth (407), `ritk-snap` face normals ×2 | none |
| Software mesh rasterising | `gaia::application::render` (`Frame`, `RenderView`, Phong) | RITK `ritk-snap/render/mesh_render.rs` (464); Electra `metis-probe/mechanical/render.rs` (240) | none (Gaia #391) |
| Mesh VTK I/O | Gaia `infrastructure/io/vtk.rs` | `ritk-vtk` polydata and unstructured I/O; CFDrs `cfd-io::vtk` re-exports `ritk-vtk` | Gaia's reader and writer need the cell types `ritk-vtk` covers. `ritk-vtk` keeps ImageData and the RITK pipeline. |

### Small geometry, arrays, sampling and dense linear algebra: Leto

| Component | Owner path | Copies | Owner gap |
| --- | --- | --- | --- |
| Points and vectors | `leto::geometry::{Point, Vector}<T, N, D, F>` | Kwavers `Position3D`, `Direction3D`, `Point3`, `Vec3` and 1,334 raw `[f64; 3]`; CFDrs `Point2D = (f64, f64)` (312 refs) and validation aliases (136); RITK `ritk-spatial` `Point<D>` and `Vector<D>` (542, f64 newtypes); Electra `geom::Point`, `Point3` | none |
| cross, normalize, dot, lerp | `Vector` methods | Kwavers about 12 private copies; RITK cross 10, normalize 8, dot 10; Helios, Hyperion, Electra `dot3`; Gaia, Helios, RITK `lerp` | Public `lerp` and `Point::lerp` (leto-ops' is private) |
| Determinant, 3×3 symmetric eigen | `FixedMatrix::determinant`, `symmetric_eigen` | Kwavers `det3` ×2; Ares `simplex.rs`; RITK `ritk-spatial/symmetric_eigen.rs` (282) and `ritk-diffusion/dti/eigen.rs` (291) | Both are f64-only, and Leto's eigen fails on repeated eigenvalues (leto #491). Move RITK's robust Kopp–Eberly solver up into Leto, generic over `FloatElement` |
| Trilinear sampling | `leto_ops::trilinear_index_space<T>` | Kwavers about 9 copies (39 call sites on `NumericsTrilinearInterpolator`); RITK 9 production sites; Helios 1 | Complex elements, through a lerp-able element bound, so Kwavers' `trilinear_interpolate_complex` goes |
| Bilinear sampling | `leto_ops::bilinear_index_space` | CFDrs staggered velocity interpolation (330, u and v written twice) | none |
| B-spline sampling | Leto | RITK at least 4 cubic basis copies across registration, filter and interpolation | Missing |
| 2-D arrays | `leto::Array2` | CFDrs `Array2D<T>` (276, 267 refs) | none |
| Dense helpers | leto-ops `matmul`, `dot` | CFDrs `mat_vec` ×2, `mat_mul`, `dot` ×2, `norm` | none |
| Tridiagonal solve | Leto | CFDrs `thomas_algorithm` | Missing |
| Sparse assembly | `leto_ops::CooMatrix::to_csr`, `spmv` | CFDrs `SparseMatrixBuilder` (386, 64 uses), `sparse/patterns.rs` (0 external uses), `matvec_csr` | Parallel COO assembly, taken from CFDrs' Moirai assembly |
| Finite differences | `leto_ops::FiniteDifference`, `FiniteDifference3D`, `Laplacian2D` | CFDrs `fd_extensions.rs` (510). Kwavers `kwavers-grid/operators` (1,640) is a candidate only: ADR 0075 leaves stencil policy with Kwavers | none |
| Quadrature and special functions | leto-ops `quadrature`, `special` | Apollo-sht and RITK-diffusion Gauss–Legendre; CFDrs `gauss_lobatto_points` and `lgl.rs` (169); `erf` in Leto, Eunomia | Gauss–Lobatto rule; `erf` accuracy (leto #528) |
| Index clamping | Leto | `clamp_index` ×6 in RITK, 1 in Coeus | Missing |

### Numerics, time and solvers

| Component | Owner | Copies | Owner gap |
| --- | --- | --- | --- |
| Time-step controllers and integrators | Horae `adaptive::AdaptiveController<T>`, `StepDecision`, Dormand–Prince, RK4, backward Euler | Kwavers `time_integration` (2,113), chemistry Dormand–Prince, bubble-dynamics controller (1,531); CFDrs three stacks: `cfd-core/compute/time` (751), `cfd-math/time_stepping` (3,333), `cfd-2d/schemes/time` (1,948). CFL limits stay with the physics | IMEX, Runge–Kutta–Chebyshev, exponential integrators, Crank–Nicolson |
| Krylov and preconditioners | Athena | Kwavers complex BiCGStab (170) and `LegacyDenseOperator` (exists only because of split Athena lines); CFDrs `gmres_matrix_free`, `DiagJacobi`, `jacobi_iteration_simd` and `gauss_seidel_simd` | none |
| FFT and frequency grids | Apollo `fftfreq<T>`, `rfftfreq<T>` | Kwavers hand-rolled DFTs ×2 and `fft_freq` ×3 (Nyquist policy stays in Kwavers) | none |
| Morphology, distance maps, level sets | Coeus, taking Gaia spacing (decision 9) | RITK `ritk-filter/morphology` (12,587), `ritk-segmentation/morphology` (2,919), `ritk-morphology` (683), distance maps (2,705), level sets (6,700); Kwavers flood fill ×3, hole filling, morphological refinement | Missing (coeus #757, #758). Coeus also needs a `gaia-cartesian` dependency, which is a leaf crate on Aequitas and Eunomia, so no cycle |
| Numeric conversion helpers | Eunomia `FloatElement`, `NumericElement` | CFDrs `management/conversion.rs` (6 functions, 203 uses) | none |
| Non-Newtonian blood models | CFDrs (decided domain-specific here) | — | Proteus may take them later; not a move in this plan |

### Hardware, SIMD and GPU

| Component | Owner | Copies | Owner gap |
| --- | --- | --- | --- |
| CPU feature detection | Hermes, in a new leaf crate `hermes-cpu` with no Eunomia dependency, which `hermes_simd::cpu` re-exports | Eunomia `convert/bulk.rs` and `packed/unpack/arch.rs`; Moirai `moirai-utils/simd/arch`; Apollo 36 inline `is_x86_feature_detected!` calls; CFDrs `compute/traits.rs` | `hermes_simd::cpu` has FMA3, AVX-VNNI and AVX-512 detectors but none for AVX2, SSE4.1, F16C or NEON, and it sits above Eunomia (Hermes depends on Eunomia), so Eunomia can't call it. A leaf crate below Eunomia keeps Hermes the owner without a cycle |
| Prefetch hint | `hermes-cpu` | Kwavers raw `_mm_prefetch` | Missing |
| SIMD traits | `hermes_simd::dispatch` generics | CFDrs `SimdOps`, `VectorizedOps`, `CfdSimdOps` (883, 18 type-suffixed methods); Moirai `SimdScalar` ×2 | none |
| CPU count | Themis or Moirai topology | CFDrs `num_cpus::get()` | none |
| GPU compute | Hephaestus `WgpuBuffer<T>`, `PoolBuffer`, stencil kernels, `Wgsl*StorageKernel` | Kwavers `kwavers-gpu` (22,084 LOC, 536 raw `wgpu::` uses in 47 files); CFDrs `cfd-core/compute/gpu` (3,827 LOC plus 488 WGSL, and 355 WGSL in `cfd-math/src/shaders`; its elementwise ops duplicate Hephaestus) | Buffer streaming and compression manager. Beamforming kernels stay in Kwavers, built on Hephaestus |
| GPU render pipelines and presenting | Hephaestus, the render and present seam of hephaestus #640 | RITK `ritk-snap/render/gpu_volume` and `gpu_mesh` (3,148 non-test LOC; the only raw-wgpu render code outside Hephaestus); Moirai `gpu_canvas.rs` and `gpu_device_loss.rs` | Missing: Hephaestus has no render-pipeline or surface API, and no browser WebGPU device acquisition or loss recovery. Volume and mesh shaders stay in RITK |
| Dispatch-limit chunking | Hephaestus `DispatchGrid`, `validate_workgroup_limit` | `ritk-wgpu-compat` (106 LOC, no code uses it, 4 manifests declare it) | none: delete it |
| Launch planning | Hephaestus `BlockWidth` plus Moirai `LaunchShape` | They complement each other (atlas ADR 0002) | A `LaunchShape` to `BlockWidth` conversion |

### Color, plots, UI and codecs

| Component | Owner | Copies | Owner gap |
| --- | --- | --- | --- |
| RGBA bytes and blending | `iris::color::Rgba8` | CFDrs `cfd-schematics` `Color` (60); RITK `ritk-annotation` `RgbaBytes`; Moirai `RgbaFrame` (moves to Métis with the presentation code) | none |
| Colormaps | `iris::color::NamedColorMap` | Kwavers `ColorScheme` (mirrors it, with a `Custom` variant that silently becomes Viridis) and example palettes; RITK `ritk-filter/colormap` (522), `ritk-annotation` overlay maps, `ritk-snap` maps in 12 files | none (Kwavers #1758 moved volume palettes) |
| Volume projection | Iris | Kwavers MIP loop writing RGBA by hand | A maximum-intensity and volume-projection view |
| Plot output | Iris plot views | CFDrs `plotters_backend` (1,271), `heatmap/svg.rs` (233), `cfd-optim/reporting/figures` (2,639 hand-written SVG); Kwavers `plotters` in 12 test and example files | An SVG backend and a raster backend for Iris plot views and 2-D primitives (paths, rectangles, text), with PNG encoding through Consus |
| PNG and other raster codecs | Consus `consus-raster` (atlas ADR 0063) | `metis-ui-lang/asset` (1,006, with its own inflate checks); Moirai WebView2 capture; RITK `ritk-png` and `image` in 15 crates; Helios `image` | PNG decode and encode. TIFF and JPEG-LS/J2K stay in RITK until Consus takes them, a later decision |
| CSV | Consus | CFDrs `cfd-io/csv` (517) | A CSV crate |
| zstd | `consus-compression` | CFDrs checkpoint manager calls zstd directly | none |
| base64 | `moirai-crypto` | `moirai-pal` capture, `moirai-http` upgrade, `metis-cli` offline, `metis-web` offline data | none: `moirai-crypto` exports `base64_decode` and `base64_decode_array<N>` |
| Browser event listeners | Moirai | Métis would otherwise copy the closure-lifetime code when it takes the DOM | Moirai's RAII listener guard and `javascript_error` aren't exported |
| UI-thread wake hook | `moirai-executor::local` | none yet; Métis polls instead | Missing: `WakeSignal`, `LocalExecutor` |
| UI widgets | Métis | Kwavers `egui 0.25` control panel (175; its state and parameter code is UI-neutral and stays) | none |
| Desktop windows | `metis-platform` `desktop` feature | RITK `ritk-snap/native_session/macos` (529, 12 functions byte-identical to Métis; its comment that the PAL ships only Windows is out of date); RITK's direct `winit` and `softbuffer`; Electra's own `minifb` window | none |
| Frame limits | Métis | `moirai-pal/src/frame.rs` duplicates `metis-platform/native/desktop/config.rs` | none |

### Tooling

| Component | Owner | Copies |
| --- | --- | --- |
| Legacy-migration audit and xtask helpers | shared xtask crate (atlas #953, roadmap 0.4.10) | CFDrs (370, nearly finished: 2 allowlist entries), Kwavers (741), Helios (1,786, 16 functions identical) |
| `assert_rejects` test helper | a shared test-support crate (roadmap 0.3.18) | identical in Consus, Gaia, Hephaestus; variant in RITK |
| `build.rs` | Moirai | identical in `moirai-executor`, `moirai-pal`, Themis |
| Allocation ledger test helper | Moirai test support | Apollo `retained_footprint.rs` duplicates 13 functions of `moirai-executor`'s ledger |

## Monomorphization opportunities

Each row collapses copies into one generic implementation. Benchmarks must show the generic path keeps the speed of the fastest copy.

| Where | Today | One generic version | Lands in |
| --- | --- | --- | --- |
| Leto | `det3` and `symmetric_eigen` are f64-only | Generic over `FloatElement`, robust on repeated eigenvalues | Wave 1 Leto patch |
| Leto | trilinear is real-only | One sampler over a lerp-able element, covering `Complex<T>` | Wave 1 Leto patch |
| Kwavers | `_complex` twins: sensor covariance ×4, `reflection_coefficient_complex`, `spherical_bessel_*_complex` ×3, KZK `apply_complex` ×3, `fft_*_complex` wrappers | Generic over Eunomia's field trait | Roadmap 0.6.10 |
| Kwavers | f64-only `Grid`, `TetrahedralMesh`, samplers | Gaia `Grid<T, 3>`, `IndexedMesh<T>`, Leto samplers | Wave 2 |
| CFDrs | `SimdOps` and `VectorizedOps` per-type methods (18) | Hermes `T::elementwise_add` and friends | Roadmap 0.2.13 |
| CFDrs | cfd-3d `*_f64` shims ×9 | Generic over `T: RealField` | Roadmap 0.6.10 |
| CFDrs | cfd-1d `real_from_f64`, `try_real_from_f64` and conversion helpers | Eunomia conversions | Roadmap 0.6.10 |
| CFDrs | three time-integration stacks (6,032 LOC) | One Horae controller and tableau set | 0.3.21 |
| RITK | 9 trilinear and 4 B-spline copies | Leto generic samplers | Roadmap 0.3.16 |
| RITK | three morphology layers (16k LOC) | One Coeus N-D implementation | Roadmap 0.3.14 |
| Apollo | `require_contiguous_1d`, `_2d`, `_3d` on `PyReadonlyArrayN` | One function over numpy's `PyReadonlyArray<T, D>`, as Leto-python does | Roadmap 0.3.18 |
| Iris | `to_premultiplied_f64`, `from_premultiplied_f64`, `interpolate_premultiplied_f64` (added Dec 19 in iris #151 and #153) | Generic over `FloatElement` | Wave 1 Iris patch |
| Gaia | `exact_f64`, `solid_angle_f64` | Generic or justified as exact-predicate kernels | Roadmap 0.6.10 |
| Hermes, Eunomia | 23 and 34 type-suffixed functions | Roadmap 0.4.13 as planned | Roadmap 0.4.13 |
| Spacing | five spacing types (Coeus, Leto-ops, Iris, RITK, Gaia) | Aequitas `GridSpacing` as the quantity, Gaia `AxisSpacing<T>` as the geometry | Wave 0 steps 0.1 and 0.2 |
| base64 | five decoders | `moirai-crypto`'s `base64_decode_array<N>` | Wave 3 step 3.2 |

Type-suffixed clone counts on Dec 19, byte readers excluded: RITK 36, Consus 34, Eunomia 34, Hermes 23, Apollo 15, Gaia 4, Helios 4, Iris 3, Leto 2, Tyche 2, Moirai 1, Horae 1, plus CFDrs 43 and Kwavers 2 with numeric suffixes and 18 non-test `_complex` twins. Roadmap rows 0.4.13 and 0.6.10 keep their Dec 13 baselines (Hermes 26, RITK 44, CFDrs 41, Apollo 14); each patch sets its target from the count on the day it opens.

## Release order

Versions are the next release of each crate from what crates.io shows on 2026-12-19. In 0.x, a minor bump is breaking and a patch is additive; Atlas's version guard (#984) also holds a patch that moves a normal dependency to another compatibility line, so every such move below is a minor. Nothing is yanked: a provider publishes, then its consumers move forward.

### Wave 0: one provider cohort

Today the providers sit on two Leto lines, two Moirai lines and an older Aequitas line, so any consumer that takes Gaia 0.11 also gets a second Leto:

- Gaia 0.11 and Leto-ops 0.55 need Leto 0.54.
- Athena-leto 0.7.1, Hephaestus-wgpu 0.36.0, Apollo-fft 0.33.0 and Coeus-optim 0.16.1 need Leto 0.53. Athena, Hephaestus, Apollo and Coeus main are still on 0.53.
- Leto-ops 0.55.0 and Apollo-fft 0.33.0 need Moirai-runtime 0.12, and Hephaestus-wgpu 0.36.0 needs Moirai-executor 0.12.
- Apollo, Coeus and Athena-hephaestus are on Hephaestus 0.35 while Hephaestus is at 0.38.
- Moirai-async 0.13.0, already published, is on Aequitas 0.11 and uses its `Frequency` in public API, and Moirai's SIMD traits (`moirai-utils` `SimdScalar` and `SimdReal`, `moirai-iter` `SimdScalar`) copy Hermes.
- RITK-vtk 0.6.0 needs Gaia 0.8.4.
- Every provider is on Aequitas 0.11. Aequitas 0.12.0 was published on Dec 17, and only Asclepius and Proteus use it.

This wave moves everyone to one Moirai line (the wave-0 Moirai cohort, 0.14 for most Moirai crates), Aequitas 0.12, Eunomia 0.13.6 and one Leto line, in this order. Members pin that cohort, not the 0.13.0 releases it replaces. Releases on the same row publish in parallel.

| Step | Releases | What changes |
| --- | --- | --- |
| −1 | `hermes-cpu` 0.1.0 (new crate), Aequitas-runtime 0.5.0 | `hermes-cpu` waits on nothing (gaps 11 and 12 below). Aequitas-runtime 0.4.0 requires Aequitas 0.11, and Consus needs it on 0.12 |
| 0.0 | Moirai 0.13 cohort, then the wave-0 Moirai cohort | The 0.13 cohort belongs to the v1.0.0 planning thread: Moirai #839 merged on Dec 19 and Moirai-core, -scheduler, -transport, -executor, -async, -pal, -sync, -iter, -parallel, -metrics and -gpu 0.13.0 are published, while Moirai-runtime and Moirai-QUIC 0.13.0 are not (crates.io shows Moirai-runtime 0.12.1). This plan then adds one Moirai minor cohort: Moirai-async onto Aequitas 0.12, `moirai-utils` and `moirai-iter` SIMD traits replaced by Hermes and `moirai-utils`' `has_avx2_support` and `has_neon_support` replaced by `hermes-cpu`. `moirai-utils` (on crates.io at 0.12.1) becomes 0.13.0, and core, async, sync, iter, executor and the other published crates that depend on it become 0.14.0; and every Moirai crate whose normal or optional dependency changes line takes its next minor, as Atlas's version guard (#984) requires. Moirai-runtime and Moirai-QUIC can publish their 0.13.0 directly on that cohort if it is ready first |
| 0.1 | Leto 0.55.0, Leto-ops 0.56.0 | Aequitas 0.12, the Moirai cohort from 0.0. Leto-ops `Spacing3` is rebuilt on Aequitas `GridSpacing` here, because its fields are public and the change is breaking |
| 0.2 | Gaia-cartesian 0.5.0, Iris-viz 0.3.0, Horae-time 0.9.0, Consus-raster 0.7.0 | Aequitas 0.12 (these four depend on Aequitas and Eunomia, and Consus-raster also on Apollo-dctdst-core, which depends on Eunomia only). Gaia-cartesian's `AxisSpacing` is rebuilt on Aequitas `GridSpacing` here, because that changes its representation |
| 0.3 | Hephaestus-core 0.39.0, -host 0.36.0 and backends 0.37.0; Gaia-mesh 0.12.0; the rest of Consus (the `consus` facade, `consus-fits`, `-hdf5`, `-hdmf`, `-netcdf`, `-nwb`, `-mat` and any other crate whose normal or optional dependency moves), each at its next minor | Leto 0.55, Aequitas 0.12, the Moirai cohort. Gaia-mesh also takes Gaia-cartesian 0.5 and Iris 0.3; Consus takes Aequitas-runtime 0.5 |
| 0.4 | Athena-core 0.7.0, Athena-leto 0.8.0 and Athena-hephaestus; Apollo-fft 0.34.0 and its family | The same cohort plus Hephaestus 0.39 |
| 0.5 | Coeus 0.17.0 | The same cohort plus Hephaestus 0.39 and Apollo 0.34 |
| 0.6 | Métis 0.6.0; RITK-vtk 0.7.0 and the RITK providers; Electra, Hyperion, Helios, Harmonia next minors | The cohort and Gaia 0.12. Métis goes first in this row, because RITK and Electra's `metis-probe` depend on it and on `moirai-pal` |

Exit check: no lockfile of a provider, of Métis, or of a member in step 0.6 holds two versions of Aequitas, Eunomia, Leto, Moirai, Gaia or Iris. Kwavers and CFDrs locks hold two of several today; they clear at their own moves, CFDrs in 0.3.9 and Kwavers in 0.5.12. This is roadmap 0.4.11's exit pulled forward for the shared type-bearing crates.

### Wave 1: owners fill their gaps

These are the gaps from the ownership map, numbered 1 to 40. Gap 39 turned out not to be one, so there are 39. Two are breaking and ship in wave 0 (gaps 13 and 40); the rest are additive patches on the wave-0 lines.

| Release | Gaps it fills | Waits for | Roadmap patch |
| --- | --- | --- | --- |
| Leto 0.55.1 | 1 public `lerp` and `Point::lerp`; 2 generic `determinant`; 3 RITK's robust `symmetric_eigen`, generic over `FloatElement` | Wave 0 step 0.1 | 0.2.14 |
| `hermes-cpu` 0.1.0 (new crate, published in wave 0 step −1), then Hermes-simd 0.12.1 re-exporting it and Eunomia 0.13.7 calling it | 11 AVX2, SSE4.1, F16C, AVX-512 and NEON detectors and an ISA level below Eunomia; 12 a prefetch hint | none | 0.2.12 for the crate, 0.2.13 for the callers |
| Leto-ops 0.56.1 | 4 complex-capable trilinear; 5 cubic B-spline basis and sampling | Wave 0 step 0.1 | 0.3.16 |
| Leto-ops 0.56.2 | 7 Gauss–Lobatto; 8 `erf` to libm accuracy (leto #528) | Leto-ops 0.56.1 | 0.3.17 |
| Leto 0.55.2 | 9 `clamp_index` | Leto 0.55.1 | 0.3.18 |
| Coeus 0.17.1 | 25 morphology on `gaia-cartesian` spacing (coeus #757) | Wave 0 steps 0.2 and 0.5 | 0.3.14 |
| Coeus 0.17.2 | 26 distance maps; 27 level sets, on the same spacing (coeus #758) | Coeus 0.17.1 | 0.3.15 |
| Gaia-cartesian 0.5.1, Gaia-mesh 0.12.1, Leto-ops 0.56.3 | 14 `cell_range(&Aabb)`; 15 `IndexBox`; 16 cylindrical and axisymmetric grid; 17 implicit-domain trait; 18 2-D polyline with exact segment intersection; 19 2-D finite-volume face geometry; 20 VTK reader and writer covering `ritk-vtk`'s mesh cell types; 6 tridiagonal solve; 10 parallel COO assembly | Wave 0 steps 0.1 to 0.3 | 0.3.19 |
| Horae-time 0.9.1 | 21 IMEX; 22 Runge–Kutta–Chebyshev; 23 exponential integrators; 24 Crank–Nicolson | Wave 0 step 0.2 | 0.3.20 |
| Moirai-executor and Moirai-pal patches on their wave-0 lines | 37 `WakeSignal` and `LocalExecutor`, with `LocalTaskHandle` built on native and re-exported; 38 exported listener guard and `javascript_error` | Wave 0 step 0.0 | 0.4.9 |
| Hephaestus-core 0.39.1, -wgpu 0.37.1 | 33 render pipeline and present seam (#640); 34 browser WebGPU device acquisition and loss recovery; 35 `LaunchShape` to `BlockWidth`; 36 buffer streaming manager | Wave 0 step 0.3 | 0.4.14 |
| Consus-raster 0.7.1, Consus CSV 0.1.0 (new crate) | 28 PNG decode and encode; 29 CSV | Wave 0 step 0.2 | 0.4.15 |
| Iris-viz 0.3.1 | 30 SVG backend; 31 raster backend; 32 volume-projection view; plus premultiplied conversions made generic over float | Consus-raster 0.7.1 | 0.4.15 |

Gaps 13 (Gaia `AxisSpacing` on Aequitas `GridSpacing`) and 40 (Leto-ops `Spacing3` on it) ship in wave 0 steps 0.2 and 0.1. Gap 39 turned out not to be one: `moirai-crypto` already exports `base64_decode` and the const-sized `base64_decode_array<N>`, so the other four decoders just call it.

### Wave 2: consumers move

Each consumer moves bottom-up through its own crates. Each crate's release is its next breaking version.

**Kwavers** (issue #1928), crate levels from the bottom: core, math, grid and signal, then field, medium and mesh, then boundary, imaging, phantom, receiver, source, transducer, physics, driver, solver, analysis, gpu, diagnostics, simulation, therapy, and the facade. All of it lands with roadmap 0.5.12, as Kwavers' 0.5 work; the hunt patches 0.2.13, 0.2.14 and 0.3.16 exempt Kwavers and leave its copies to 0.5.12.

1. Core, math and grid onto the wave-0 cohort. `Grid` gets accessors first, then is backed by `gaia_cartesian::Grid<f64, 3>`; the 3,726 field reads move to accessors in the same release. Bounds onto `Aabb` plus `cell_range`. Small-geometry helpers onto Leto.
2. Mesh onto `IndexedMesh` and `Aabb`; BEM geometry onto Gaia normals and Leto vectors.
3. Medium, physics and solver: samplers onto Leto, controllers onto Horae, BiCGStab onto Athena; delete `LegacyDenseOperator` and the second Athena line.
4. Analysis: marching cubes onto Gaia, `ColorScheme` onto `NamedColorMap`, MIP onto Iris, the egui panel onto Métis.
5. GPU: `kwavers-gpu` buffers, memory pools and stencil kernels onto Hephaestus; beamforming and thermal-acoustic shaders stay.
6. Tests and examples: `plotters`, `image` and `png` onto Iris and Consus.

**CFDrs** (issue #829), from the bottom: cfd-core and cfd-io, then cfd-math and cfd-schematics, then cfd-schematic-mesh and cfd-1d, then cfd-2d, cfd-3d, cfd-validation, cfd-optim and cfd-python. Three workspace releases:

- **CFDrs 0.4.0** (roadmap 0.3.9): the wave-0 cohort; `StructuredGrid2D`, `Grid2D` spacing and the staggered coordinate math onto `gaia_cartesian::Grid<T, 2, P>`; `Array2D` onto `leto::Array2`.
- **CFDrs 0.5.0** (roadmap 0.3.21):
  1. cfd-core: delete `geometry/mesh` and use `ElementLayout`; delete the 0-impl `Geometry` trait; conversion helpers onto Eunomia; CPU detection onto `hermes-cpu`; time stack onto Horae.
  2. cfd-io: zstd onto `consus-compression`, VTK onto Gaia.
  3. cfd-math: SIMD onto Hermes generics; sparse builder and `matvec_csr` onto Leto; matrix-free GMRES onto Athena; time stepping onto Horae; finite differences onto Leto-ops.
  4. cfd-2d: `Face<T>` onto Gaia face geometry; bilinear onto Leto; Jacobi and Gauss–Seidel kernels onto Athena; Thomas onto Leto.
  5. cfd-3d: `BifurcationMesh` onto Gaia; dense helpers and Lobatto onto Leto; `_f64` shims made generic.
- **CFDrs 0.6.0** (roadmap 0.4.15):
  1. cfd-schematics: `Color` onto `Rgba8`; plotters and the hand-written SVG onto Iris backends; `Point2D` onto Leto; polylines onto Gaia.
  2. cfd-optim: figures onto Iris SVG.
  3. cfd-io: CSV onto Consus.
- The xtask audit retires or moves to the shared crate with roadmap 0.4.10. The hunt patch 0.2.13 exempts CFDrs and leaves its detection and `SimdOps` to 0.3.21.

**RITK** (issue #1678):

- With the owner patches: samplers and the symmetric eigen solver onto Leto (0.2.14, 0.3.16); morphology, distance maps and level sets onto Coeus (0.3.14, 0.3.15); `ritk-filter` marching cubes and `ritk-vtk` normals, smoothing and mesh I/O onto Gaia (0.3.19); colormaps onto Iris and PNG onto Consus (0.4.15).
- In 0.4.14, all of `ritk-snap`'s rendering: it turns on `metis-platform/desktop` and deletes the copied macOS host, moves its CPU mesh renderer onto Gaia's `Frame` (RITK #1659 merged on Dec 19), and moves its GPU passes onto the Hephaestus render seam. `ritk-wgpu-compat` is deleted.

**Electra**: `metis-probe` `FacetMesh`, `Bounds3` and `Point3` onto Gaia and Leto, its renderer onto Gaia's `Frame`, its `minifb` window onto `metis-platform`, with roadmap 0.5.12.

**Smaller moves**: Helios trilinear onto Leto (0.3.16); Apollo and Eunomia detection onto `hermes-cpu` (0.2.13); Moirai SIMD traits and CPU detector onto Hermes in wave 0 step 0.0; Gauss–Legendre in Apollo-sht onto Leto (0.3.17).

### Wave 3: windows and webviews to Métis

Runs alongside wave 2, since it touches different members.

| Step | Release | Change |
| --- | --- | --- |
| 3.0 | — | Prerequisites land: Moirai #789 (reactor waker registration, overlaps the hook) and #833; Métis #693 (heavy overlap with `metis-platform`) and #667 |
| 3.1 | Moirai-executor and Moirai-pal patches | The hook and listener exports, from wave 1 |
| 3.2 | Métis 0.7.0 | Win32 window, tray, menus, hotkeys, dialog, clipboard, startup, `window_event`, `window_accessibility` and accesskit into `metis-platform`; WebView2 host and `webview_limits` with it; `moirai-webview` into `metis-host`; `wasm/dom`, canvas and validation into `metis_web::dom`; `wasm/webview` into `metis-webview-page`; duplicate frame limits removed; 250 ms and 16 ms ticks replaced by the hook; base64 onto `moirai-crypto` |
| 3.3 | Hephaestus 0.39.1 from wave 1, then a Métis 0.7 patch | Métis's GPU canvas switches to Hephaestus browser WebGPU; `canvas_recovery` gate re-run |
| 3.4 | The next Moirai minor cohort | After 3.3 and Consus PNG. The moved code is deleted from `moirai-pal`; accesskit, webview2-com, png, serde_json and the Win32 UI features drop; `moirai-webview` leaves the workspace. Because `moirai-executor` depends on `moirai-pal`, and `moirai-runtime` on the executor, this is a stack-wide line move: every crate whose normal or optional dependency changes line takes its next minor in the same pin train, Moirai's own crates and the members on `moirai-runtime` alike. So the deletion rides the next Moirai cohort that is happening anyway, rather than forcing one of its own; until then the moved modules stay in `moirai-pal`, deprecated and unused by Métis |
| 3.5 | Métis 0.8.0 | Onto that Moirai cohort, with the rest of the stack |
| 3.6 | RITK `ritk-snap` | As in wave 2, roadmap 0.4.14; it needs Métis 0.7 |

## Roadmap changes

The cohort becomes 0.2.12, so the three v0.2 hunt patches move up one: CPU detection is now 0.2.13, small geometry 0.2.14 and activations 0.2.15. Existing roadmap patches that this plan fills in:

| Patch | What this plan puts in it |
| --- | --- |
| 0.2.13 | CPU detection through the new `hermes-cpu` leaf crate; Eunomia and Apollo detection onto it. Kwavers and CFDrs are exempt, moving in 0.5.12 and 0.3.21; Moirai's detector and SIMD traits moved in 0.2.12 |
| 0.2.14 | Leto small geometry, including the robust symmetric eigen from RITK; RITK and Helios switch, Kwavers in 0.5.12 |
| 0.2.15 | Activations, after decision 11 |
| 0.3.9 | CFDrs 0.4.0: grids, `Array2D` onto Leto and the staggered coordinate math onto `Grid<Centered>` |
| 0.3.14, 0.3.15 | Coeus morphology and distance maps on `gaia-cartesian` spacing; RITK's and Kwavers' copies move |
| 0.3.16, 0.3.17 | Leto samplers including complex trilinear and B-splines, with RITK and Helios switching and Kwavers in 0.5.12; `erf`, Gauss–Lobatto |
| 0.3.18 | `clamp_index` added to the helper list |
| 0.4.9 | Wave 3 steps 3.0 to 3.2: Métis 0.7.0 takes the Moirai presentation code with the hook |
| 0.4.10 | Shared xtask; CFDrs' audit retires |
| 0.5.12 | All of Kwavers' moves, plus Electra and Hyperion |
| 0.6.10 | Kwavers `_complex` twins and CFDrs `_f64` shims added |

New patches, which take the total from 123 to 131:

| Patch | Scope | Extra review | Exit check | Runs |
| --- | --- | --- | --- | --- |
| 0.1.18 | ADR 0077 accepted; ownership map rows from this plan added to the ratchet's map | Judge checks each row against the owner's code | Map committed | Parallel |
| 0.2.12 | Wave 0 provider cohort: `hermes-cpu`, the wave-0 Moirai cohort on Aequitas 0.12 with Hermes SIMD traits and detection, all of Consus, and Métis 0.6.0 | Lock duplicates checked per member | No two lines of Aequitas, Eunomia, Leto, Moirai, Gaia or Iris in a provider's, Métis's or a step-0.6 member's lock | After the Moirai 0.13 cohort |
| 0.3.19 | Gaia and Leto owner gaps: `cell_range`, `IndexBox`, cylindrical grid, implicit domains, 2-D polylines, face geometry, VTK mesh I/O, tridiagonal solve, parallel COO assembly; RITK marching cubes and `ritk-vtk` mesh code move | Parity against each consumer's copy | Releases out; no marching cubes or mesh normals left in RITK | After 0.2.12 |
| 0.3.20 | Horae IMEX, Runge–Kutta–Chebyshev, exponential and Crank–Nicolson integrators | Order-of-accuracy tests | Horae-time release out | Parallel |
| 0.3.21 | CFDrs 0.5.0: meshes, time stacks, sparse, Krylov, CPU detection and SIMD onto their owners | Replays from 0.3.10 still green | CFDrs 0.5.0 out; no CFDrs mesh, controller, Krylov or detector copy left | After 0.3.19, 0.3.20 |
| 0.4.14 | Hephaestus render and present seam and browser WebGPU; all of RITK's viewer rendering and Métis's GPU canvas move | `canvas_recovery` WebDriver gate; device-loss replay | No raw wgpu render code outside Hephaestus | After 0.4.9 |
| 0.4.15 | Iris SVG and raster backends, Consus PNG and CSV; CFDrs 0.6.0, Kwavers plotters, RITK colormaps and PNG, Métis and Moirai PNG move | Pixel and SVG golden files | No plotters and no PNG decoder outside Consus | Parallel |
| 0.4.16 | The next Moirai cohort, without the presentation code, with Métis 0.8.0 and every member on `moirai-runtime` taking its minor in the same pin train | SemVer and version-guard check per crate | `moirai-pal` has no window, webview or DOM code; one Moirai line in every lock | After 0.4.9, 0.4.14, 0.4.15 |

## Decisions this plan adopted

**D11. Activations.** Decision 10 gave activations to Hephaestus, but Hephaestus depends on Leto, so Leto's CPU activations can't call it. Adopted on 2026-12-20: the activation op types and their scalar math are defined once in Leto, and Hephaestus provides the device kernels for those same types. That removes the Coeus, Hephaestus and Leto copies without a cycle. It changes 0.2.15. ADR 0077 was accepted the same day.

The other choices in this plan follow the existing map and decisions: CPU detection stays with Hermes through a leaf crate; mesh VTK I/O goes to Gaia because Gaia owns mesh I/O; base64 goes to `moirai-crypto` because it is the lowest member that needs it; blood rheology stays in CFDrs.

## How this was checked

Four read-only audits on 2026-12-19, of Kwavers at `e199d9da`, CFDrs at `3c571e3`, the other 28 members at their default branches, and Moirai, Métis, Hephaestus and RITK for the presentation split. Line counts are approximate and come from the files themselves; call-site counts are grep counts. Published versions and dependency requirements come from the crates.io API on the same day. Issue states for Leto and Coeus were read from code and git history.
