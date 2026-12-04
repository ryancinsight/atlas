use std::path::{Path, PathBuf};

use super::member::{Member, normalize_lexically};
use super::source::ProviderCatalog;
use crate::Error;

fn member(path: &str, url: &str) -> Member {
    Member {
        path: PathBuf::from(path),
        url: url.to_string(),
    }
}

#[test]
fn ambiguous_path_identity_fails_instead_of_selecting_a_provider() {
    let mut members = vec![
        member("/stack/repos/provider", "https://example/left"),
        member("/stack/repos/provider", "https://example/right"),
    ];
    for _ in 0..2 {
        let catalog = ProviderCatalog::new(&members);
        let roots = catalog.roots(|path| Some(normalize_lexically(path)));
        let error = roots
            .owner(Path::new("/stack/repos/provider/crate"))
            .expect_err("ambiguous provider identity");
        let Error::Manifest { path, message } = error else {
            panic!("expected ambiguous path error, got {error}");
        };
        assert_eq!(path, "/stack/repos/provider/crate");
        assert_eq!(message, "path names multiple registered providers");
        members.reverse();
    }
}

#[test]
fn most_specific_path_owner_is_independent_of_registration_order() {
    let mut members = vec![
        member("/stack/repos/provider", "https://example/left"),
        member("/stack/repos/provider", "https://example/right"),
        member("/stack/repos/provider/nested", "https://example/nested.git"),
    ];
    for _ in 0..2 {
        let catalog = ProviderCatalog::new(&members);
        let roots = catalog.roots(|path| Some(normalize_lexically(path)));
        let resolved = roots
            .owner(Path::new("/stack/repos/provider/nested/crate"))
            .expect("most specific owner");
        let nested = roots
            .owner(Path::new("/stack/repos/provider/nested"))
            .expect("nested root identity");
        assert!(resolved.is_some());
        assert_eq!(resolved, nested);
        members.reverse();
    }
}

#[test]
fn lexical_source_resolution_rejects_escape_and_textual_prefix_collisions() {
    let members = [member("/stack/repos/provider", "https://example/provider")];
    let catalog = ProviderCatalog::new(&members);
    let roots = catalog.roots(|path| Some(normalize_lexically(path)));
    for path in [
        "/stack/repos/provider/../outside",
        "/stack/repos/provider-suffix",
    ] {
        let resolved = roots.owner(Path::new(path)).expect("resolve path");
        assert_eq!(resolved, None, "outside path {path}");
    }
}
