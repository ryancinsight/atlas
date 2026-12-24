"""Run one seeded script through Kleio and SQLite and compare every row set.

SQLite is the independent oracle for the shared subset: inserts, updates and
deletes by primary key, explicit and implicit transactions, rejected duplicates,
abandoned transactions, and reopening from the files.
"""

import random
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

SEEDS = range(40)
STEPS = 120


def script(seed: int) -> list[str]:
    """A random history that never relies on state the two engines define differently."""
    rng = random.Random(seed)
    lines = ["CREATE TABLE revisions (id INTEGER PRIMARY KEY, subject TEXT, version INTEGER)"]
    open_transaction = False
    for _ in range(STEPS):
        key, subject, version = rng.randrange(1, 16), rng.choice("abc"), rng.randrange(1, 5)
        action = rng.randrange(10)
        if action < 4:
            lines.append(f"INSERT INTO revisions VALUES ({key}, 'phantom-{subject}', {version})")
        elif action == 4:
            lines.append(f"UPDATE revisions SET version = {version} WHERE id = {key}")
        elif action == 5:
            lines.append(f"DELETE FROM revisions WHERE id = {key}")
        elif action == 6 and not open_transaction:
            lines.append("BEGIN")
            open_transaction = True
        elif action == 7 and open_transaction:
            lines.append(rng.choice(["COMMIT", "ROLLBACK"]))
            open_transaction = False
        elif action == 8:
            # Closing the database abandons an open transaction.
            lines.append("REOPEN")
            open_transaction = False
        else:
            lines.append(f"SELECT * FROM revisions WHERE id = {key}")
        lines.append("SELECT * FROM revisions")
    return lines


def run_sqlite(lines: list[str], path: Path) -> list[tuple[str, list[str]]]:
    connection = sqlite3.connect(path, isolation_level=None)
    results = []
    for line in lines:
        rows, status = [], "ok"
        if line == "REOPEN":
            connection.close()
            connection = sqlite3.connect(path, isolation_level=None)
        else:
            try:
                rows = ["\t".join(map(str, row)) for row in connection.execute(line)]
            except sqlite3.Error:
                status = "error"
        results.append((status, sorted(rows)))
    connection.close()
    return results


def run_kleio(binary: str, lines: list[str], directory: Path) -> list[tuple[str, list[str]]]:
    output = subprocess.run(
        [binary, directory], input="\n".join(lines) + "\n", capture_output=True, text=True, check=True
    ).stdout
    results, rows = [], []
    for line in output.splitlines():
        if line in ("ok", "error"):
            results.append((line, sorted(rows)))
            rows = []
        else:
            rows.append(line)
    return results


def main() -> None:
    binary = sys.argv[1]
    statements = rejected = 0
    for seed in SEEDS:
        lines = script(seed)
        with tempfile.TemporaryDirectory() as scratch:
            expected = run_sqlite(lines, Path(scratch, "oracle.sqlite"))
            actual = run_kleio(binary, lines, Path(scratch, "kleio"))
        if len(actual) != len(expected):
            raise SystemExit(f"seed {seed}: {len(actual)} results for {len(expected)} statements")
        for number, (line, want, got) in enumerate(zip(lines, expected, actual), 1):
            if want != got:
                raise SystemExit(f"seed {seed}, statement {number}: {line}\nSQLite: {want}\nKleio:  {got}")
        statements += len(lines)
        rejected += sum(status == "error" for status, _ in expected)
    if not rejected:
        raise SystemExit("the scripts never provoked a rejected statement")
    print(f"{statements} statements agree with SQLite {sqlite3.sqlite_version}, {rejected} of them rejected")


if __name__ == "__main__":
    main()
