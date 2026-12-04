#!/usr/bin/env python3
"""Enumerate the public Python namespace of one installed framework wheel.

Run with the interpreter of an isolated environment that holds exactly one
frozen release. The probe imports the framework, which is the point: it
observes the runtime export surface that source and documentation extraction
cannot see. It writes no files besides the JSON on stdout and makes no network
access. A census describes reachable names only; it is not semantic evidence.

Traversal rules (stable, documented in docs/parity/reference/census/README.md):
- A module's names are the union of its public ``dir()`` entries, its
  ``__all__``, its loaded public child modules (from ``sys.modules``) and,
  for module subclasses, the public attributes their class adds.
- A submodule is walked once, under the first public path that reaches it in
  breadth-first order. Later paths to the same module are recorded as aliases
  and not walked again. Modules outside the framework's own packages are
  recorded as foreign and not walked.
- A class contributes every public ``dir()`` name. Names defined in the
  ``__dict__`` of its framework-owned MRO are ``member`` rows; names reaching
  it only from foreign bases are ``inherited`` rows. Nested framework classes expand
  recursively. Protocol-buffer message classes (whose ``__module__`` is a
  synthetic proto package) count as framework classes and add their descriptor's
  field, nested-type and enum-value names. ``types.SimpleNamespace`` values
  expand one level.
  Members are listed once, under the first path reaching the class; later
  paths are recorded in ``aliases`` and resolve to those members. Module
  aliases are recorded there too, mapped to the walked module path.
- Attribute access that raises is recorded as an error row, never dropped.
- With ``--import-submodules`` every installed submodule of the framework
  packages whose dotted components neither start with ``_``, equal
  ``test``/``tests`` nor end in ``_test`` is imported first, so lazily
  loaded public modules become attributes of their parents. Import failures
  are recorded as error rows.
"""

import argparse
import contextlib
import hashlib
import importlib
import importlib.metadata
import inspect
import json
import os
import pkgutil
import platform
import sys
import types
import warnings
from collections import deque


def distribution(name):
    """Installed version plus the SHA-256 of its RECORD, which hashes every file."""
    dist = importlib.metadata.distribution(name)
    record = dist.read_text("RECORD") or ""
    return {"version": dist.version,
            "record_sha256": hashlib.sha256(record.encode("utf-8")).hexdigest(),
            "record_files": len(record.splitlines())}


def public_names(module):
    """Public ``dir()`` names, ``__all__`` and loaded public child modules.

    ``__all__`` can omit reachable attributes and packages can delete the
    attribute of a loaded submodule (``torch.optim`` does), so the union is
    the reachable surface. Child modules come from ``sys.modules``.
    """
    names = {n for n in dir(module) if not n.startswith("_")}
    if type(module) is not types.ModuleType:
        # Module subclasses (torch.backends.cudnn) expose class-level properties.
        names.update(n for n in dir(type(module)) if not n.startswith("_")
                     and not hasattr(types.ModuleType, n))
    exported = getattr(module, "__all__", None)
    if isinstance(exported, (list, tuple)):
        names.update(n for n in exported if isinstance(n, str))
    if hasattr(module, "__path__"):
        prefix = module.__name__ + "."
        names.update(key[len(prefix):] for key in list(sys.modules)
                     if key.startswith(prefix) and "." not in key[len(prefix):]
                     and not key[len(prefix):].startswith("_") and sys.modules[key] is not None)
    return sorted(names)


def lookup(module, name):
    try:
        return getattr(module, name)
    except AttributeError:
        child = sys.modules.get(f"{module.__name__}.{name}")
        if child is None:
            raise
        return child


def owned(name, packages):
    return isinstance(name, str) and any(name == p or name.startswith(p + ".") for p in packages)


def owned_class(cls, packages):
    """Framework classes, including generated ones whose ``__module__`` is synthetic.

    Protocol-buffer classes carry their proto package (``xla.tsl.protobuf``)
    as ``__module__``; no such module is importable, so a class reached
    through an owned module with an unimportable module name counts as owned.
    """
    module = getattr(cls, "__module__", None)
    return owned(module, packages) or (isinstance(module, str) and module not in sys.modules
                                       and hasattr(cls, "DESCRIPTOR"))


def kind_of(value):
    if isinstance(value, types.ModuleType):
        return "module"
    if inspect.isclass(value):
        return "class"
    if isinstance(value, types.SimpleNamespace):
        return "namespace"
    if callable(value):
        return "callable"
    return "data"


def public_dir(value):
    try:
        return {n for n in dir(value) if not n.startswith("_")}
    except Exception:  # noqa: BLE001 - a broken __dir__ contributes nothing
        return set()


def class_members(cls, packages):
    """Map public member names to ``member`` or ``inherited``.

    ``member`` names are defined by the class, a framework-owned base, or a
    protocol-buffer descriptor. ``inherited`` names reach the class only from
    a foreign base (``tuple.count``, ``Message.ByteSize``).
    """
    own = set()
    for base in inspect.getmro(cls):
        if base is cls or owned(getattr(base, "__module__", None), packages):
            own.update(n for n in vars(base) if not n.startswith("_"))
    descriptor = getattr(cls, "DESCRIPTOR", None)
    for table in ("fields_by_name", "nested_types_by_name", "enum_values_by_name"):
        try:
            own.update(n for n in getattr(descriptor, table, None) or () if not n.startswith("_"))
        except Exception:  # noqa: BLE001 - a non-protobuf DESCRIPTOR contributes nothing
            pass
    members = {n: "inherited" for n in public_dir(cls) - own}
    members.update((n, "member") for n in own)
    return sorted(members.items())


SKIPPED_COMPONENTS = {"test", "tests"}


def import_submodules(packages, errors):
    pending = deque(packages)
    imported = 0
    while pending:
        name = pending.popleft()
        try:
            module = importlib.import_module(name)
        except BaseException as error:  # noqa: BLE001 - SystemExit/import errors are evidence
            errors.append([name, f"import:{type(error).__name__}"])
            continue
        imported += 1
        for info in pkgutil.iter_modules(getattr(module, "__path__", None) or []):
            if (info.name.startswith("_") or info.name in SKIPPED_COMPONENTS
                    or info.name.endswith("_test")):
                continue
            child = f"{name}.{info.name}"
            if info.ispkg:
                pending.append(child)
            else:
                try:
                    importlib.import_module(child)
                    imported += 1
                except BaseException as error:  # noqa: BLE001
                    errors.append([child, f"import:{type(error).__name__}"])
    return imported


def census(root, display, packages, submodules=False):
    warnings.simplefilter("ignore")
    rows, errors, aliases = {}, [], {}
    top = importlib.import_module(root)
    imported = import_submodules(packages, errors) if submodules else 0
    seen_modules = {id(top): display}
    seen_classes = {}
    queue = deque([(display, top)])
    rows[display] = "module"

    def expand_class(path, cls):
        pending = deque([(path, cls)])
        while pending:
            owner_path, owner = pending.popleft()
            for member, kind in class_members(owner, packages):
                child = f"{owner_path}.{member}"
                if child in rows:
                    continue
                rows[child] = kind
                try:
                    value = inspect.getattr_static(owner, member)
                except AttributeError:
                    try:
                        value = getattr(owner, member)
                    except Exception:  # noqa: BLE001 - instance-only fields stay rows
                        continue
                if inspect.isclass(value) and owned_class(value, packages):
                    if id(value) in seen_classes:
                        aliases.setdefault(child, seen_classes[id(value)])
                        continue
                    seen_classes[id(value)] = child
                    pending.append((child, value))

    while queue:
        path, module = queue.popleft()
        try:
            names = public_names(module)
        except Exception as error:  # noqa: BLE001 - an unlistable module is evidence
            errors.append([path, f"list:{type(error).__name__}"])
            continue
        for name in names:
            child = f"{path}.{name}"
            try:
                value = lookup(module, name)
            except Exception as error:  # noqa: BLE001 - recorded, not dropped
                errors.append([child, type(error).__name__])
                continue
            kind = kind_of(value)
            if kind == "module":
                if not owned(getattr(value, "__name__", None), packages):
                    rows[child] = "foreign-module"
                    continue
                if id(value) in seen_modules:
                    rows[child] = "module-alias"
                    aliases[child] = seen_modules[id(value)]
                    continue
                seen_modules[id(value)] = child
                rows[child] = "module"
                queue.append((child, value))
                continue
            if kind == "namespace":
                rows[child] = "data"
                for member in sorted(n for n in vars(value) if not n.startswith("_")):
                    rows.setdefault(f"{child}.{member}", "member")
                continue
            rows[child] = kind
            if kind == "class" and owned_class(value, packages):
                if id(value) in seen_classes:
                    aliases[child] = seen_classes[id(value)]
                    continue
                seen_classes[id(value)] = child
                expand_class(child, value)
    return rows, errors, aliases, imported


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("root", help="importable top-level package")
    parser.add_argument("--display", help="public spelling of the root (tensorflow -> tf)")
    parser.add_argument("--package", action="append", default=[],
                        help="additional framework-owned package prefix")
    parser.add_argument("--distribution", action="append", default=[],
                        help="distribution whose installed version to record")
    parser.add_argument("--import-submodules", action="store_true",
                        help="import every public installed submodule before walking")
    args = parser.parse_args()
    packages = [args.root, *args.package]
    # Imported modules may print; keep stdout (Python and native) for the JSON only.
    sys.stdout.flush()
    saved = os.dup(1)
    os.dup2(2, 1)
    try:
        with contextlib.redirect_stdout(sys.stderr):
            rows, errors, aliases, imported = census(args.root, args.display or args.root,
                                                    packages, args.import_submodules)
    finally:
        sys.stdout.flush()
        os.dup2(saved, 1)
        os.close(saved)
    json.dump({
        "root": args.root,
        "display": args.display or args.root,
        "packages": packages,
        "python": platform.python_version(),
        "implementation": sys.implementation.name,
        "platform": platform.platform(terse=True),
        "machine": platform.machine(),
        "distributions": {d: distribution(d) for d in args.distribution},
        "import_submodules": args.import_submodules,
        "imported_submodules": imported,
        "rows": sorted(rows.items()),
        "aliases": sorted(aliases.items()),
        "errors": sorted(errors),
    }, sys.stdout, separators=(",", ":"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
