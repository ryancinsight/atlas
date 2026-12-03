"""Frozen reference documents and explicit supplemental identities, without name dedupe."""

from collections import Counter
from pathlib import Path

from atlas_parity_schema import (api_identity, digest, fields, file_sha256, https, local_path, need,
                                 nonempty, read_json, revision, unique)

FRAMEWORKS = {"numpy", "jax", "pytorch", "tensorflow"}


def _documents(root: Path, framework: str, documents: list[dict],
               indexed: dict | None) -> tuple[list[dict], int]:
    # A receipt needs identities for collision checks within a framework.
    # Drop that index when the next framework starts, keeping no API payloads.
    rows = {} if indexed is None else indexed
    symbols = set()
    receipts = []
    for snapshot in documents:
        fields(snapshot, {"version": str, "path": str, "sha256": str, "records": int,
                          "unique_symbols": int, "public_surface_complete": bool,
                          "semantics_complete": bool}, framework)
        digest(snapshot["sha256"], framework)
        path = local_path(root, snapshot["path"])
        need(file_sha256(path) == snapshot["sha256"],
             f"{framework}: snapshot content hash drift")
        data = read_json(path)
        fields(data, {"framework": str, "version": str, "source_revision": str,
                      "records": list, "sources": list, "extraction": dict}, framework)
        need(data["framework"] == framework and data["version"] == snapshot["version"],
             f"{framework}: reference version mismatch")
        revision(data["source_revision"], framework)
        need(bool(data["sources"]), f"{framework}: no extraction sources")
        source_urls = {}
        source_paths = set()
        for source in data["sources"]:
            fields(source, {"sha256": str}, framework)
            digest(source["sha256"], framework)
            if "url" in source:
                https(source["url"], framework)
            else:
                nonempty(source.get("path"), framework)
            if "path" in source:
                source_paths.add(source["path"])
            url = source.get("url")
            if url is None:
                url = (f"https://github.com/{data['source_repository']}/blob/"
                       f"{data['source_revision']}/{source['path']}")
            need(url not in source_urls, f"{framework}: duplicate source manifest identity")
            source_urls[url] = source
        extraction = data["extraction"]
        for key in ("source_count", "source_files_downloaded_and_hash_verified"):
            if key in extraction:
                need(extraction[key] == len(source_urls), f"{framework}: source count drift")
        need(len(data["records"]) == snapshot["records"] > 0, f"{framework}: record count drift")
        counts = data.get("counts", {})
        if counts:
            need(counts.get("records") == len(data["records"]), f"{framework}: declared count mismatch")
        else:
            need(data["extraction"].get("unique_symbol_records") == len(data["records"]),
                 f"{framework}: declared count mismatch")
        for axis, aggregate in (("kind", "by_kind"), ("domain", "by_domain"), ("stability", "by_stability")):
            declared = counts.get(aggregate, extraction.get(f"counts_{aggregate}"))
            if declared is not None:
                need(declared == dict(Counter(row[axis] for row in data["records"])),
                     f"{framework}: {axis} aggregate drift")
        if "unique_symbols" in counts:
            need(counts["unique_symbols"] == snapshot["unique_symbols"], f"{framework}: unique symbol aggregate drift")
        if "declaration_occurrences" in extraction:
            need(extraction["declaration_occurrences"] == sum(len(row.get("occurrences", [])) for row in data["records"]),
                 f"{framework}: declaration occurrence count drift")
        occurrence_counts = Counter(row["source"].split("#", 1)[0] for row in data["records"])
        for row in data.get("documentation_records", []):
            occurrence_counts[row["source"].split("#", 1)[0]] += 1
        documentation = data.get("documentation_records", [])
        documentation_counts = data.get("documentation_counts", {})
        if documentation_counts:
            need(documentation_counts.get("records") == len(documentation) and
                 documentation_counts.get("unique_symbols") == len({row["symbol"] for row in documentation}),
                 f"{framework}: documentation aggregate drift")
            for axis in ("kind", "domain", "stability"):
                need(documentation_counts.get(f"by_{axis}") == dict(Counter(row[axis] for row in documentation)),
                     f"{framework}: documentation {axis} aggregate drift")
        need(occurrence_counts.keys() <= source_urls.keys(), f"{framework}: API source absent from source manifest")
        for url, source in source_urls.items():
            if "observed_entries" in source:
                need(source["observed_entries"] == occurrence_counts[url],
                     f"{framework}: per-source declaration count drift")
                if "parsed_entries" in source:
                    need(source["parsed_entries"] == source["observed_entries"], f"{framework}: source parse loss")
        complete = data["extraction"].get("public_surface_complete", data["extraction"].get("complete"))
        need(type(complete) is bool and complete == snapshot["public_surface_complete"],
             f"{framework}: completeness claim differs from extraction")
        document_symbols = set()
        for row in data["records"]:
            fields(row, {"domain": str, "stability": str}, framework)
            identity = api_identity(framework, data["version"], row)
            need(identity not in rows, f"{framework}: duplicate API identity {identity}")
            https(row["source"], identity)
            for occurrence in row.get("occurrences", []):
                fields(occurrence, {"path": str, "line": int}, identity)
                need(occurrence["path"] in source_paths and occurrence["line"] > 0,
                     f"{identity}: occurrence absent from source manifest or invalid line")
            need(row.get("framework", framework) == framework and
                 row.get("version", data["version"]) == data["version"], f"{identity}: per-row version drift")
            rows[identity] = (None if indexed is None else
                              {**row, "framework": framework, "version": data["version"]})
            document_symbols.add(row["symbol"])
        need(len(document_symbols) == snapshot["unique_symbols"], f"{framework}: symbol count drift")
        symbols.update(document_symbols)
        receipts.append({
            "path": snapshot["path"],
            "sha256": snapshot["sha256"],
            "source_revision": data["source_revision"],
            "source_files": len(source_urls),
            "records": snapshot["records"],
            "unique_symbols": snapshot["unique_symbols"],
            "documentation_records": len(documentation),
            "public_surface_complete": complete,
        })
    return receipts, len(symbols)


def _scan_frozen(root: Path, snapshots: list[dict], indexed: dict | None) -> list[dict]:
    frozen = unique(snapshots, "framework", "reference snapshot")
    need(set(frozen) == FRAMEWORKS, "all four reference frameworks are required")
    summary = []
    for framework, snapshot in frozen.items():
        documents = [snapshot]
        supplements = snapshot.get("supplements", [])
        need(type(supplements) is list, f"{framework}: supplements must be a list")
        for supplement in supplements:
            fields(supplement, {"framework": str, "version": str}, f"{framework}: supplement")
            need(supplement["framework"] == framework and supplement["version"] == snapshot["version"],
                 f"{framework}: supplement changes frozen release")
            documents.append(supplement)
        parts, unique_symbols = _documents(root, framework, documents, indexed)
        summary.append({"framework": framework, "version": snapshot["version"],
                        "records": sum(part["records"] for part in parts),
                        "unique_symbols": unique_symbols, "documents": len(parts),
                        "public_surface_complete": all(part["public_surface_complete"] for part in parts),
                        "artifacts": parts})
    return summary


def references(root: Path, snapshots: list[dict]) -> tuple[dict, list[dict]]:
    rows = {}
    summary = _scan_frozen(root, snapshots, rows)
    for framework in summary:
        del framework["artifacts"]
    return rows, summary


def reference_inventory(root: Path, snapshots: list[dict]) -> list[dict]:
    """Validate the frozen inputs and return their receipts without indexing API payloads."""
    return _scan_frozen(root, snapshots, None)
