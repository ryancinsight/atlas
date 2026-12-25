"""Check Kleio's answers over seeded histories against a model and SQLite.

The model is the definition of a keyed table: a finite map from key to row, with
a working copy while a transaction is open. It predicts the status and the rows
of every statement without a database. SQLite, which shares no code with Kleio,
must give the same answers, so a mistake in the model shows as well.
"""

import random
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

SEEDS = range(40)
STEPS = 120

Answer = tuple[str, list[str]]


class Model:
    def __init__(self) -> None:
        self.committed: dict[int, tuple[str, int]] = {}
        self.working: dict[int, tuple[str, int]] | None = None

    def answer(self, action: str, key: int, subject: str, version: int) -> Answer:
        table = self.committed if self.working is None else self.working
        if action == "begin":
            self.working = dict(self.committed)
        elif action == "commit":
            self.committed, self.working = table, None
        elif action in ("rollback", "reopen"):
            # Closing the database abandons an open transaction.
            self.working = None
        elif action == "insert":
            if key in table:
                return "error", []
            table[key] = (subject, version)
        elif action == "update" and key in table:
            table[key] = (table[key][0], version)
        elif action == "delete":
            table.pop(key, None)
        elif action in ("find", "scan"):
            keys = table if action == "scan" else table.keys() & {key}
            return "ok", sorted(f"{key}\t{table[key][0]}\t{table[key][1]}" for key in keys)
        return "ok", []


SQL = {
    "create": "CREATE TABLE revisions (id INTEGER PRIMARY KEY, subject TEXT, version INTEGER)",
    "insert": "INSERT INTO revisions VALUES ({key}, '{subject}', {version})",
    "update": "UPDATE revisions SET version = {version} WHERE id = {key}",
    "delete": "DELETE FROM revisions WHERE id = {key}",
    "find": "SELECT * FROM revisions WHERE id = {key}",
    "scan": "SELECT * FROM revisions",
    "begin": "BEGIN",
    "commit": "COMMIT",
    "rollback": "ROLLBACK",
    "reopen": "REOPEN",
}


def history(seed: int) -> tuple[list[str], list[Answer]]:
    """The statements of one random history, and the answers that the model predicts."""
    rng, model = random.Random(seed), Model()
    lines, answers = [], []

    def run(action: str) -> None:
        lines.append(SQL[action].format(key=key, subject=subject, version=version))
        answers.append(model.answer(action, key, subject, version))

    key, subject, version = 0, "", 0
    run("create")
    for _ in range(STEPS):
        key, version = rng.randrange(1, 16), rng.randrange(1, 5)
        subject = f"phantom-{rng.choice('abc')}"
        choices = ["insert"] * 4 + ["update", "delete", "find", "find", "reopen"]
        choices += ["begin"] if model.working is None else ["commit", "rollback"]
        run(rng.choice(choices))
        run("scan")
    return lines, answers


def run_sqlite(lines: list[str], path: Path) -> list[Answer]:
    connection = sqlite3.connect(path, isolation_level=None)
    answers = []
    for line in lines:
        rows, status = [], "ok"
        if line == "REOPEN":
            connection.close()
            connection = sqlite3.connect(path, isolation_level=None)
        else:
            try:
                rows = ["\t".join(map(str, row)) for row in connection.execute(line)]
            except sqlite3.IntegrityError:
                status = "error"
        answers.append((status, sorted(rows)))
    connection.close()
    return answers


def run_kleio(binary: str, lines: list[str], directory: Path) -> list[Answer]:
    output = subprocess.run(
        [binary, directory], input="\n".join(lines) + "\n", capture_output=True, text=True, check=True
    ).stdout
    answers, rows = [], []
    for line in output.splitlines():
        if line in ("ok", "error"):
            answers.append((line, sorted(rows)))
            rows = []
        else:
            rows.append(line)
    if rows:
        raise SystemExit(f"rows after the last statement: {rows}")
    return answers


def main() -> None:
    binary = sys.argv[1]
    statements = rejected = 0
    for seed in SEEDS:
        lines, predicted = history(seed)
        with tempfile.TemporaryDirectory() as scratch:
            engines = {
                "SQLite": run_sqlite(lines, Path(scratch, "oracle.sqlite")),
                "Kleio": run_kleio(binary, lines, Path(scratch, "kleio")),
            }
        for engine, answers in engines.items():
            if len(answers) != len(lines):
                raise SystemExit(f"seed {seed}: {engine} gave {len(answers)} answers to {len(lines)} statements")
            for number, (line, want, got) in enumerate(zip(lines, predicted, answers), 1):
                if want != got:
                    raise SystemExit(f"seed {seed}, statement {number}: {line}\nmodel: {want}\n{engine}: {got}")
        statements += len(lines)
        rejected += sum(status == "error" for status, _ in predicted)
    if not rejected:
        raise SystemExit("the histories never provoked a rejected statement")
    print(
        f"Kleio and SQLite {sqlite3.sqlite_version} give the predicted answer "
        f"to {statements} statements, {rejected} of them rejected"
    )


if __name__ == "__main__":
    main()
