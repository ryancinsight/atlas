//! Synthetic catalog consumer-boundary tests for Kleio's transactional profile.
//!
//! The catalog refuses a fresh revision ID whose expected parent is stale. It has
//! inserted the row by then, so Kleio's rollback must undo it and leave the committed
//! head intact across reopening. A torn trailing WAL append must reopen cleanly
//! without losing committed revisions.
use kleio::{Connection, QueryResult, Value};
use std::collections::BTreeMap;
use std::path::Path;

#[derive(Debug, PartialEq, Eq)]
struct RevisionRow {
    parent_id: i64,
    subject: String,
    digest: String,
}

fn current_head(db: &mut Connection) -> i64 {
    let QueryResult::Data(table) = db
        .query("SELECT headid FROM cataloghead WHERE slot = 1")
        .expect("read cataloghead")
    else {
        panic!("expected data rows from cataloghead");
    };
    let rows: Vec<_> = table.rows().collect();
    assert_eq!(rows.len(), 1, "cataloghead must contain exactly one row");
    match rows[0].values.as_slice() {
        [Value::Integer(head_id)] => *head_id,
        other => panic!("unexpected cataloghead row: {other:?}"),
    }
}

fn all_revisions(db: &mut Connection) -> BTreeMap<i64, RevisionRow> {
    let QueryResult::Data(table) = db
        .query("SELECT id, parentid, subject, digest FROM revisions")
        .expect("read revisions")
    else {
        panic!("expected data rows from revisions");
    };
    table
        .rows()
        .map(|row| match row.values.as_slice() {
            [
                Value::Integer(id),
                Value::Integer(parent_id),
                Value::Text(subject),
                Value::Text(digest),
            ] => (
                *id,
                RevisionRow {
                    parent_id: *parent_id,
                    subject: subject.clone(),
                    digest: digest.clone(),
                },
            ),
            other => panic!("unexpected revision row: {other:?}"),
        })
        .collect()
}

fn init_catalog(directory: &Path) -> Connection {
    let mut db = Connection::open_transactional(directory).expect("open transactional profile");
    db.execute(
        "CREATE TABLE revisions (id INTEGER PRIMARY KEY, parentid INTEGER, subject TEXT, digest TEXT)",
    )
    .expect("create revisions table");
    db.execute("CREATE TABLE cataloghead (slot INTEGER PRIMARY KEY, headid INTEGER)")
        .expect("create cataloghead table");
    db.execute("BEGIN").expect("begin init");
    db.execute("INSERT INTO revisions VALUES (1, 0, 'dataset-a', 'sha256-rev-a')")
        .expect("insert revision A");
    db.execute("INSERT INTO cataloghead VALUES (1, 1)")
        .expect("set head to A");
    db.execute("COMMIT").expect("commit init");
    db
}

fn publish_revision(
    db: &mut Connection,
    expected_parent: i64,
    new_id: i64,
    subject: &str,
    digest: &str,
) -> Result<(), String> {
    db.execute("BEGIN").map_err(|e| e.to_string())?;
    let insert = format!(
        "INSERT INTO revisions VALUES ({new_id}, {expected_parent}, '{subject}', '{digest}')"
    );
    if let Err(err) = db.execute(&insert) {
        let _ = db.execute("ROLLBACK");
        return Err(err.to_string());
    }
    // The row is already in the transaction, so a refusal depends on Kleio's rollback.
    let head = current_head(db);
    if head != expected_parent {
        db.execute("ROLLBACK").map_err(|e| e.to_string())?;
        return Err(format!(
            "stale parent revision: expected {expected_parent}, found {head}"
        ));
    }
    let update = format!("UPDATE cataloghead SET headid = {new_id} WHERE slot = 1");
    if let Err(err) = db.execute(&update) {
        let _ = db.execute("ROLLBACK");
        return Err(err.to_string());
    }
    db.execute("COMMIT").map_err(|e| e.to_string())?;
    Ok(())
}

#[test]
fn synthetic_catalog_rejects_stale_revision_and_preserves_committed_head_across_reopen() {
    let scratch = tempfile::tempdir().unwrap();
    let directory = scratch.path().join("catalog");

    // 1. Create initial revision A (id = 1, head = 1).
    let mut db = init_catalog(&directory);
    assert_eq!(current_head(&mut db), 1);

    // 2. Publish revision B (id = 2) expecting parent A (1).
    publish_revision(&mut db, 1, 2, "dataset-b", "sha256-rev-b").unwrap();
    assert_eq!(current_head(&mut db), 2);

    // 3. Reject fresh revision ID C (id = 3) expecting stale parent A (1).
    let err = publish_revision(&mut db, 1, 3, "dataset-c", "sha256-rev-c")
        .expect_err("fresh revision ID with stale parent must be rejected");
    assert!(
        err.contains("stale parent revision: expected 1, found 2"),
        "unexpected rejection message: {err}"
    );

    // The connection is still open, so only the rollback can have removed C.
    assert!(!all_revisions(&mut db).contains_key(&3));

    // 4. Reopen and verify committed head B remains current and C is absent.
    drop(db);
    let mut reopened = Connection::open_transactional(&directory).unwrap();
    assert_eq!(current_head(&mut reopened), 2);
    let revs = all_revisions(&mut reopened);
    assert_eq!(revs.len(), 2);
    assert!(!revs.contains_key(&3));
    assert_eq!(
        revs.get(&2),
        Some(&RevisionRow {
            parent_id: 1,
            subject: "dataset-b".into(),
            digest: "sha256-rev-b".into(),
        })
    );

    // 5. Publish revision C (id = 3) expecting current head B (2) and verify across reopen.
    publish_revision(&mut reopened, 2, 3, "dataset-c", "sha256-rev-c").unwrap();
    drop(reopened);

    let mut final_db = Connection::open_transactional(&directory).unwrap();
    assert_eq!(current_head(&mut final_db), 3);
    let final_revs = all_revisions(&mut final_db);
    assert_eq!(final_revs.len(), 3);
    assert_eq!(
        final_revs.get(&3),
        Some(&RevisionRow {
            parent_id: 2,
            subject: "dataset-c".into(),
            digest: "sha256-rev-c".into(),
        })
    );
}

#[test]
fn torn_trailing_wal_append_reopens_cleanly_and_preserves_committed_catalog() {
    let scratch = tempfile::tempdir().unwrap();
    let directory = scratch.path().join("torn-catalog");
    let wal = directory.join("rows.db.wal");

    let mut db = init_catalog(&directory);
    publish_revision(&mut db, 1, 2, "dataset-b", "sha256-rev-b").unwrap();
    let after_b = std::fs::read(&wal).unwrap().len();
    publish_revision(&mut db, 2, 3, "dataset-c", "sha256-rev-c").unwrap();
    drop(db);

    let full = std::fs::read(&wal).unwrap();
    assert!(full.len() > after_b + 24);
    let truncated_len = after_b + 24;
    let file = std::fs::OpenOptions::new().write(true).open(&wal).unwrap();
    file.set_len(truncated_len as u64).unwrap();
    file.sync_all().unwrap();
    drop(file);

    // Reopening trims the unfinished append and restores the committed catalog at B.
    let mut recovered = Connection::open_transactional(&directory).unwrap();
    assert!(
        recovered.removed_log_bytes() > 0,
        "expected torn trailing bytes to be removed"
    );
    assert_eq!(current_head(&mut recovered), 2);
    let revs = all_revisions(&mut recovered);
    assert_eq!(revs.len(), 2);
    assert!(!revs.contains_key(&3));

    // Publishing C expecting B now succeeds and persists across reopen.
    publish_revision(&mut recovered, 2, 3, "dataset-c", "sha256-rev-c").unwrap();
    drop(recovered);

    let mut verified = Connection::open_transactional(&directory).unwrap();
    assert_eq!(verified.removed_log_bytes(), 0);
    assert_eq!(current_head(&mut verified), 3);
    assert_eq!(all_revisions(&mut verified).len(), 3);
}
