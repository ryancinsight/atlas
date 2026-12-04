//! Index Git's NUL-delimited metadata without copying unrelated entries.

use std::collections::BTreeMap;

pub(super) fn gitlinks(tree: &[u8]) -> BTreeMap<&[u8], &[u8]> {
    records(tree, |entry| {
        let (identity, path) = split(entry, b'\t')?;
        let revision = identity.strip_prefix(b"160000 commit ")?;
        let name = path.strip_prefix(b"repos/")?;
        Some((name, revision))
    })
}

pub(super) fn urls(config: &[u8]) -> BTreeMap<&[u8], &[u8]> {
    records(config, |entry| {
        // Git emits a valueless key without a newline. It still replaces
        // any earlier value under the same key, just as `git config --get` does.
        let (key, value) = split(entry, b'\n').unwrap_or((entry, &[]));
        let name = key
            .strip_prefix(b"submodule.repos/")?
            .strip_suffix(b".url")?;
        Some((name, value))
    })
}

fn records<'a>(
    output: &'a [u8],
    parse: impl FnMut(&'a [u8]) -> Option<(&'a [u8], &'a [u8])>,
) -> BTreeMap<&'a [u8], &'a [u8]> {
    output.split(|&byte| byte == 0).filter_map(parse).collect()
}

fn split(input: &[u8], delimiter: u8) -> Option<(&[u8], &[u8])> {
    let separator = input.iter().position(|&byte| byte == delimiter)?;
    Some((&input[..separator], &input[separator + 1..]))
}

#[cfg(test)]
mod tests {
    use super::urls;

    #[test]
    fn config_index_keeps_the_last_value_including_valueless_keys() {
        let index = urls(
            b"submodule.repos/a.url\nfirst\0submodule.repos/a.url\nlast\0\
              submodule.repos/b.url\nfirst\0submodule.repos/b.url\0",
        );
        assert_eq!(
            index.get(b"a".as_slice()).copied(),
            Some(b"last".as_slice())
        );
        assert_eq!(index.get(b"b".as_slice()).copied(), Some(b"".as_slice()));
    }
}
