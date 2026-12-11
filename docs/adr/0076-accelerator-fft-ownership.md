# ADR 0076: Apollo owns accelerator FFTs

- Status: Accepted
- Date: 2026-12-10
- Related: [ADR 0001](0001-gpu-accelerator-substrate.md), [ADR 0004](0004-hephaestus-kernel-seam.md), [Apollo #780](https://github.com/ryancinsight/apollo/issues/780)
- Supersedes: [Apollo ADR 0006](https://github.com/ryancinsight/apollo/blob/main/docs/adr/0006-fft-hephaestus-dispatch.md), the backend ownership section of [Apollo ADR 0030](https://github.com/ryancinsight/apollo/blob/main/docs/adr/0030-cuda-fft-provider.md), and [Hephaestus ADR 0053](https://github.com/ryancinsight/hephaestus/blob/master/docs/adr/0053-provider-owned-multidimensional-fft.md)

## Decision

Apollo owns FFT shape and axis validation, execution plans, the staged radix
schedule, coefficient preparation, and the CUDA and WGSL transform kernels.
Hephaestus provides typed device buffers, provenance, kernel preparation,
immutable bound dispatch, command streams, and submission. Leto describes
operand layout. Extents and axis indices are dimensionless integer counts.

| Design | Correctness | Downstream migration | Performance | Memory |
|---|---|---|---|---|
| Apollo owns the WGPU and CUDA kernels | One typed staged-radix schedule and parameter ABI. WGPU contract tests and the CPU/CUDA differential checks run in Apollo. | STFT, NUFFT, validation, and Kwavers PSTD use Apollo. Hephaestus retains a transition window for the old API. | Prepared commands enter the caller's existing compute pass. Kwavers continues to submit the FFT and physics kernels together. | Plans retain the original GPU buffer handles and one reusable workspace pair where staging is required. |
| Apollo API over a Hephaestus FFT engine | One engine is possible, with transform planning and numerical validation split across repositories. | Mostly import changes after both backends use the same engine. | The existing pass and submission structure can carry over. | Existing scratch and operand ownership can carry over. |
| Keep the backend split | The CUDA and WGPU parameter layouts and schedules can drift independently. | Existing callers continue to bind backend-specific FFT APIs. | Each backend evolves its execution strategies independently. | Separate implementations require separate resource qualification. |

Adopt Apollo ownership. Preserve the unscaled forward and normalized inverse,
the WGPU rank-one through rank-three selected-axis API, the native binary16
capability check, and typed capacity diagnostics. The CUDA plan retains its
one-dimensional radix-two f32 contract and device-evaluated roots. Its stage
parameters share the WGPU ABI. The dialects may select different strategies
and coefficient representations for the same mathematical transform.

## Rollout and qualification

1. Expose Hephaestus's retained single-group dispatch and buffer provenance to
   consumers. Allow downstream users of the legacy FFT API to migrate while
   it remains available.
2. Move the implementation, device contracts and throughput benchmark to
   Apollo. Migrate STFT, NUFFT, validation and Kwavers PSTD. Review the provider
   pins and publish compatible versions in dependency order.
3. Retire the old FFT exports, plans, kernels and benchmark in Hephaestus
   after the migration. Keep the generic dispatch API available throughout.
4. Require Vulkan execution of the moved contract suite. Compare native
   binary16 and f32 with independent direct DFTs, exercise fused and staged
   radix and Bluestein, and verify foreign-device rejection and exact
   resource preflight. Run the CUDA differential when a CUDA device is
   available. Compare warmed PSTD passes on the same device with the same
   workload and preserve the caller's submission count and scratch size.
