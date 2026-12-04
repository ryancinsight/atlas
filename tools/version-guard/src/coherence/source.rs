//! Resolve a dependency to its registered provider before looking up a package.

use std::borrow::Cow;
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use crate::error::Error;

use super::manifest::DependencySpec;
use super::member::{Member, normalize_lexically};

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub(super) struct ProviderId(usize);

fn git_identity(mut url: &str) -> Cow<'_, str> {
    while let Some((prefix, suffix)) = url.split_at_checked(url.len().saturating_sub(4)) {
        if !suffix.eq_ignore_ascii_case(".git") {
            break;
        }
        url = prefix;
    }
    if url.bytes().any(|byte| byte.is_ascii_uppercase()) {
        Cow::Owned(url.to_ascii_lowercase())
    } else {
        Cow::Borrowed(url)
    }
}

/// Assign each canonical source one identity shared by both path views.
pub(super) struct ProviderCatalog<'a> {
    members: Vec<(&'a Member, ProviderId)>,
    urls: BTreeMap<String, ProviderId>,
}

impl<'a> ProviderCatalog<'a> {
    pub(super) fn new(members: &'a [Member]) -> Self {
        let mut urls = BTreeMap::new();
        let mut local = BTreeMap::new();
        let members = members
            .iter()
            .enumerate()
            .map(|(index, member)| {
                let id = ProviderId(index);
                let id = if member.url.is_empty() {
                    *local.entry(normalize_lexically(&member.path)).or_insert(id)
                } else {
                    *urls
                        .entry(git_identity(&member.url).into_owned())
                        .or_insert(id)
                };
                (member, id)
            })
            .collect();
        Self { members, urls }
    }

    pub(super) fn roots<R>(&self, resolve: R) -> ProviderRoots<R>
    where
        R: Fn(&Path) -> Option<PathBuf>,
    {
        let mut roots = BTreeMap::new();
        for &(member, id) in &self.members {
            if let Some(path) = resolve(&member.path) {
                roots
                    .entry(path)
                    .and_modify(|owner| {
                        if *owner != Some(id) {
                            *owner = None;
                        }
                    })
                    .or_insert(Some(id));
            }
        }
        ProviderRoots { roots, resolve }
    }

    pub(super) fn dependency<R>(
        &self,
        dependency: &DependencySpec,
        declaring_directory: Option<&Path>,
        roots: &ProviderRoots<R>,
    ) -> Result<Option<ProviderId>, Error>
    where
        R: Fn(&Path) -> Option<PathBuf>,
    {
        if let Some(path) = dependency.path.as_deref() {
            return match declaring_directory {
                Some(directory) => roots.owner(&directory.join(path)),
                None => Ok(None),
            };
        }
        Ok(dependency
            .git
            .as_deref()
            .and_then(|url| self.urls.get(git_identity(url).as_ref()).copied()))
    }
}

/// Root paths resolved once for a particular view. A present entry with no ID
/// marks conflicting registrations of the same root.
pub(super) struct ProviderRoots<R> {
    roots: BTreeMap<PathBuf, Option<ProviderId>>,
    resolve: R,
}

impl<R> ProviderRoots<R>
where
    R: Fn(&Path) -> Option<PathBuf>,
{
    /// Select the closest root, consulting an ambiguous ancestor only if it
    /// would actually own the candidate.
    pub(super) fn owner(&self, path: &Path) -> Result<Option<ProviderId>, Error> {
        let Some(resolved) = (self.resolve)(path) else {
            return Ok(None);
        };
        match resolved
            .ancestors()
            .find_map(|directory| self.roots.get(directory))
        {
            Some(Some(id)) => Ok(Some(*id)),
            Some(None) => Err(Error::Manifest {
                path: path.display().to_string(),
                message: String::from("path names multiple registered providers"),
            }),
            None => Ok(None),
        }
    }
}
