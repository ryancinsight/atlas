//! Evaluate requirements against their provider's indexed package versions.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use crate::error::Error;

use super::manifest::{PackageIndex, ParsedManifest, WorkspaceIndex, workspace_root};
use super::requirement::matches_requirement;
use super::source::{ProviderCatalog, ProviderId, ProviderRoots};
use super::{CoherenceFinding, CoherenceOptions, DependencySource};

pub(super) type RegistryIndex<'a> = BTreeMap<&'a str, Option<(ProviderId, &'a str)>>;

/// Build a unique name index of publishable packages across registered providers.
///
/// Any package name declared as publishable by two distinct providers maps to
/// `None` so registry matching never guesses an owner.
pub(super) fn build_registry_index<'a, R>(
    manifests: &'a [ParsedManifest],
    workspaces: &WorkspaceIndex<'a>,
    roots: &ProviderRoots<R>,
) -> Result<RegistryIndex<'a>, Error>
where
    R: Fn(&Path) -> Option<PathBuf>,
{
    let mut index = RegistryIndex::new();
    for manifest in manifests {
        if !manifest.publishable {
            continue;
        }
        let Some(name) = manifest.package_name.as_deref() else {
            continue;
        };
        let version = manifest.package_version.as_deref().or_else(|| {
            if manifest.package_version_workspace {
                workspace_root(manifest, workspaces).and_then(|workspace| workspace.version)
            } else {
                None
            }
        });
        let Some(version) = version else {
            continue;
        };
        let Some(provider) = roots.owner(&manifest.path)? else {
            continue;
        };
        index
            .entry(name)
            .and_modify(|slot| {
                if let Some((existing, _)) = *slot
                    && existing != provider
                {
                    *slot = None;
                }
            })
            .or_insert(Some((provider, version)));
    }
    Ok(index)
}

pub(super) fn check_requirements<R>(
    manifests: &[ParsedManifest],
    packages: &PackageIndex<'_>,
    workspaces: &WorkspaceIndex<'_>,
    catalog: &ProviderCatalog<'_>,
    roots: &ProviderRoots<R>,
    registry_index: Option<&RegistryIndex<'_>>,
    options: CoherenceOptions,
) -> Result<(usize, Vec<CoherenceFinding>), Error>
where
    R: Fn(&Path) -> Option<PathBuf>,
{
    let mut findings = Vec::new();
    let mut checked = 0;
    for manifest in manifests {
        let workspace = workspace_root(manifest, workspaces);
        let consumer_provider = if options.include_registry {
            roots.owner(&manifest.path)?
        } else {
            None
        };
        for dependency in &manifest.dependencies {
            let inherited = workspace
                .filter(|_| dependency.workspace)
                .and_then(|owner| {
                    owner
                        .dependencies
                        .get(dependency.key.as_str())
                        .map(|&spec| (spec, Some(owner.directory)))
                });
            let (dependency, directory) =
                inherited.unwrap_or_else(|| (dependency, manifest.path.parent()));
            let package_name = dependency.package.as_deref().unwrap_or(&dependency.key);
            let resolved =
                if let Some(provider) = catalog.dependency(dependency, directory, roots)? {
                    let source = if dependency.path.is_some() {
                        DependencySource::Path
                    } else {
                        DependencySource::Git
                    };
                    packages
                        .get(&provider)
                        .and_then(|names| names.get(package_name))
                        .map(|&actual| (source, actual))
                } else if options.include_registry
                    && dependency.path.is_none()
                    && dependency.git.is_none()
                    && dependency.registry.is_none()
                {
                    registry_index
                        .and_then(|index| index.get(package_name))
                        .and_then(|entry| *entry)
                        .filter(|(provider, _)| consumer_provider != Some(*provider))
                        .map(|(_, actual)| (DependencySource::Registry, actual))
                } else {
                    None
                };
            let Some((source, actual)) = resolved else {
                continue;
            };
            let Some(required) = dependency.version.as_deref() else {
                continue;
            };
            checked += 1;
            let satisfies =
                matches_requirement(required, actual).map_err(|source| Error::Manifest {
                    path: manifest.display_path.clone(),
                    message: source.to_string(),
                })?;
            if !satisfies {
                let reason = match source {
                    DependencySource::Registry => {
                        "registry requirement does not accept current first-party package version"
                    }
                    DependencySource::Path | DependencySource::Git => {
                        "requirement does not accept current package version"
                    }
                };
                findings.push(CoherenceFinding {
                    consumer: manifest.consumer.clone(),
                    manifest: manifest.display_path.clone(),
                    dependency: dependency.key.clone(),
                    package: package_name.to_string(),
                    required: required.to_string(),
                    actual: actual.to_string(),
                    source,
                    reason: String::from(reason),
                });
            }
        }
    }
    Ok((checked, findings))
}
