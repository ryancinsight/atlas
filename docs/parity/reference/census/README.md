# Installed-wheel runtime census

WP-001 needs an extraction-independent check of each frozen denominator. The
documentation and golden inventories record what each release *declares*. This
census records what the exact installed wheels *expose*. The join between the
two is checked on every `atlas-parity.py check`. The census admits, removes or
promotes no identity, and it grants no semantic, stability or parity credit.
`public_surface_complete` stays false.

## Captured releases

| Census | Installed distributions | Imported submodules | Canonical rows |
| --- | --- | ---: | ---: |
| `numpy` | numpy 2.5.4 | 73 | 9,426 |
| `jax` | jax 0.12.0.1, jaxlib 0.12.0.1 | 223 | 17,942 |
| `pytorch` | torch 2.14.1 | 840 | 79,850 |
| `tensorflow` | tensorflow 2.21.0, keras 3.15.1 | 2,325 | 110,606 |
| `tensorflow-legacy-keras` | the same plus tf_keras 2.21.0, `TF_USE_LEGACY_KERAS=1` | 3,130 | 119,942 |

All captures ran on CPython 3.13.18, Linux x86_64, CPU only, on 2026-12-04.
Each census file records the interpreter, the platform and the SHA-256 of
every distribution's installed `RECORD`. The index binds every census file by
hash.

## Reconciliation

Each frozen Python symbol is classified once. *Present* means it resolves to
a runtime row, directly or through a recorded module or class alias.
*Foreign* means it lies under a re-exported module that the wheel does not
ship. *Outside rule* means it has an underscore component, which the census
never enumerates. *Absent* means none of these apply.

| Census | Inventory symbols | Present | Foreign | Outside rule | Absent | Runtime-only rows |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| NumPy | 1,630 | 1,488 | 0 | 140 | 2 | 7,347 |
| JAX | 1,700 | 1,689 | 1 | 2 | 8 | 14,397 |
| PyTorch | 9,066 | 8,681 | 0 | 215 | 170 | 66,190 |
| TensorFlow (Keras 3) | 23,379 | 18,353 | 1 | 857 | 4,168 | 73,210 |
| TensorFlow (legacy Keras) | 23,379 | 21,587 | 1 | 857 | 934 | 77,446 |

NumPy also has 1,110 C-API and other non-Python declarations, which the
census cannot observe. The residual absent in every configuration is 2 NumPy,
8 JAX, 170 PyTorch and 37 TensorFlow symbols.

### Findings

- **TensorFlow goldens describe the legacy Keras route.** Under the default
  Keras 3 runtime, 4,168 golden symbols are absent. Of those, 1,161 are
  `tf.compat.v1.layers` members, and access to these layer classes raises
  "not available with Keras 3". Most of the rest are Keras 2 base-class
  members of `tf.metrics` and `tf.optimizers.legacy`/`experimental` classes.
  With `tf_keras` 2.21.0 routing, only 934 remain. Of those, 897 are Keras 3
  `tf.keras` exports that the legacy route replaces. The 37 left in both
  configurations are the Keras 2 `build_from_config`, `get_build_config`,
  `load_own_variables` and `save_own_variables` members of nine
  `tf.compat.v1.nn.rnn_cell` classes, plus `tf.compat.v1.app.flags`. The
  scope decision below settles which route counts.
- **NumPy** misses only `numpy.complex192` and `numpy.float96`. Both are
  platform-dependent extended-precision aliases that x86_64 Linux does not
  define.
- **JAX** misses eight documented names: `jax.lax.psend`/`precv`,
  `jax.scipy.special.lpmn`/`lpmn_values`, the two
  `jax.export.*_supported_serialization_version` constants,
  `jax.experimental.pallas.core_map` and
  `jax.experimental.pallas.tpu.BufferedRefBase`. The one foreign symbol,
  `jax.extend.backend.ifrt_proxy`, is a jaxlib module.
- **PyTorch** misses fall into four groups: optional dependencies that are
  not installed (tensorboard, etcd, z3); instance-only attributes, and
  dataclass or `TypedDict` fields; CUDA-build objects reached through
  instance attributes (`torch.backends.cuda.matmul`, `torch.ops.symm_mem`);
  and `torch.ao.quantization.quantize`, a function that shadows its own
  submodule. The probe also records 37 errors, among them `__all__` entries
  with no attribute, such as `torch.sparse.solve` and five
  `torch.distributed.rpc` names.
- **Runtime-only rows** are extraction-gap candidates, not denominator
  additions. They include undocumented helpers, re-exported internals
  (`numpy.core`, `tf.v2`, `tf.dtensor`) and class members. Admission still
  requires the public-scope policy.

## Scope decision: unique components only

Ryan decided on 2026-12-04 that parity covers only unique components of
TensorFlow, Keras or Torch, never a duplicate of one across them. The default
Keras 3 route is therefore the denominator, and Keras components count once,
under Keras. The legacy `tf_keras` route re-provides Keras components, so the
4,131 golden symbols that only that route reaches are duplicates and out of
scope. The check reports them as `duplicate_route_only` in `scope_residual`,
and only the 37 symbols absent from every configuration stay extraction gaps.
Applying the same rule between frameworks needs semantic review, because a
shared name does not prove a duplicate component.

## Inspect and reproduce

```sh
python3 scripts/atlas-parity-census.py jax absent
python3 scripts/atlas-parity-census.py tensorflow absent --configuration every
python3 scripts/atlas-parity-census.py numpy runtime-only --prefix numpy.linalg
python3 scripts/parity/census/capture.py      # recompute the index offline
```

To recapture, install each release in its own virtual environment. Create
these environments outside the checkout. Then run:

```sh
python3 -m venv /tmp/np && /tmp/np/bin/pip install numpy==2.5.4
python3 -m venv /tmp/jx && /tmp/jx/bin/pip install jax==0.12.0.1 jaxlib==0.12.0.1 numpy==2.5.4
python3 -m venv /tmp/pt && /tmp/pt/bin/pip install torch==2.14.1 numpy==2.5.4
python3 -m venv /tmp/tf && /tmp/tf/bin/pip install tensorflow==2.21.0 keras==3.15.1 numpy==2.5.4
python3 -m venv /tmp/tl && /tmp/tl/bin/pip install tensorflow==2.21.0 keras==3.15.1 tf-keras==2.21.0 numpy==2.5.4
python3 scripts/parity/census/capture.py --python numpy=/tmp/np/bin/python \
  --python jax=/tmp/jx/bin/python --python pytorch=/tmp/pt/bin/python \
  --python tensorflow=/tmp/tf/bin/python --python tensorflow:legacy-keras=/tmp/tl/bin/python
```

The capture script runs [`probe.py`](../../../../scripts/parity/census/probe.py)
with `python -I` from an empty directory. This stops a sibling directory,
such as a virtual environment named `jax`, from shadowing a framework import.
The script clears framework environment variables and pins CPU execution.
The probe's docstring states the traversal rules, and
`scripts/tests/test_parity_census_probe.py` covers them. The join and its
drift checks are covered by `scripts/tests/test_atlas_parity_census.py`.

Recaptures are reproducible byte for byte, except for one JAX binding. The
module-level loop variable `jax.experimental.jet.lax_internal.t` refers to
whichever literal class a set iteration yields last, and that order varies
between processes. Its members and one class alias can therefore swap. The
join counts do not change.
