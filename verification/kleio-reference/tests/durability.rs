//! A writer process that dies must keep its commits and lose nothing else's exclusivity.
use kleio::{Connection, Value};
use std::io::{BufRead, BufReader, Write};
use std::path::Path;
use std::process::{Child, Command, Stdio};

/// A separate process that has run `script` and still holds the database open.
fn writer(directory: &Path, script: &[&str]) -> Child {
    let mut child = Command::new(env!("CARGO_BIN_EXE_atlas-kleio-reference"))
        .arg(directory)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    let mut answers = BufReader::new(child.stdout.take().unwrap()).lines();
    let input = child.stdin.as_mut().unwrap();
    for statement in script {
        writeln!(input, "{statement}").unwrap();
        assert_eq!(answers.next().unwrap().unwrap(), "ok", "{statement}");
    }
    child
}

fn rows(directory: &Path) -> Vec<Vec<Value>> {
    let mut database = Connection::open_transactional(directory).unwrap();
    let rows = database.query_all("SELECT * FROM revisions").unwrap();
    rows.into_iter().map(|row| row.values).collect()
}

#[test]
fn a_killed_writer_keeps_its_commits_and_loses_its_open_transaction() {
    let scratch = tempfile::tempdir().unwrap();
    let directory = scratch.path().join("catalog");
    let mut child = writer(
        &directory,
        &[
            "CREATE TABLE revisions (id INTEGER PRIMARY KEY, subject TEXT, version INTEGER)",
            "INSERT INTO revisions VALUES (1, 'phantom-a', 1)",
            "BEGIN",
            "INSERT INTO revisions VALUES (2, 'phantom-a', 2)",
            "COMMIT",
            "BEGIN",
            "UPDATE revisions SET version = 9 WHERE id = 1",
            "DELETE FROM revisions WHERE id = 2",
            "INSERT INTO revisions VALUES (3, 'phantom-b', 1)",
        ],
    );
    assert!(
        Connection::open_transactional(&directory).is_err(),
        "a second writer must be refused while the first lives"
    );
    // The process gets no chance to flush, roll back or close.
    child.kill().unwrap();
    child.wait().unwrap();

    let row = |id, version| {
        vec![
            Value::Integer(id),
            Value::Text("phantom-a".into()),
            Value::Integer(version),
        ]
    };
    let mut found = rows(&directory);
    found.sort_by_key(|row| match row[0] {
        Value::Integer(id) => id,
        _ => panic!("the key is an integer"),
    });
    assert_eq!(found, [row(1, 1), row(2, 2)]);
}
