//! Run a SQL script against Kleio's transactional profile and print its rows.
//!
//! Usage: `atlas-kleio-reference DIRECTORY < script.sql`. Each input line is one
//! statement. `REOPEN` closes the database and opens it again from its files.
//! Each row prints as tab-separated values, and each statement ends with `ok`
//! or `error`, so another engine's run of the same script can be compared.
use kleio::{Connection, QueryResult, Value};
use std::io::{self, BufRead, Write};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let directory = std::env::args_os()
        .nth(1)
        .ok_or("a database directory is required")?;
    let mut database = Some(Connection::open_transactional(&directory)?);
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().lines() {
        let statement = line?;
        if statement == "REOPEN" {
            // The writer lease ends with the connection, before the next one starts.
            drop(database.take());
            database = Some(Connection::open_transactional(&directory)?);
            writeln!(out, "ok")?;
            continue;
        }
        let connection = database.as_mut().ok_or("the database is closed")?;
        match connection.execute(&statement) {
            Ok(QueryResult::Data(table)) => {
                for row in table.rows() {
                    let values = row.values.iter().map(text).collect::<Result<Vec<_>, _>>()?;
                    writeln!(out, "{}", values.join("\t"))?;
                }
                writeln!(out, "ok")?;
            }
            Ok(_) => writeln!(out, "ok")?,
            Err(reason) => {
                eprintln!("{statement}: {reason}");
                writeln!(out, "error")?;
            }
        }
    }
    Ok(())
}

fn text(value: &Value) -> Result<String, String> {
    match value {
        Value::Integer(value) => Ok(value.to_string()),
        Value::Text(value) => Ok(value.clone()),
        other => Err(format!(
            "the script selects only integers and text, not {other:?}"
        )),
    }
}
