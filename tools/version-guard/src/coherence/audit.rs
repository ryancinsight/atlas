//! Evaluate requirements against their provider's indexed package versions.

use std::path::{Path, PathBuf};

use crate::error::Error;

use super::CoherenceFinding;
use super::manifest::{PackageIndex, ParsedManifest, WorkspaceIndex, workspace_root};
use super::requirement::matches_requirement;
use super::source::{ProviderCatalog, ProviderRoots};

pub(super) fn check_requirements<R>(
    manifests: &[ParsedManifest],
    packages: &PackageIndex<'_>,
    workspaces: &WorkspaceIndex<'_>,
    catalog: &ProviderCatalog<'_>,
    roots: &ProviderRoots<R>,
) -> Result<(usize, Vec<CoherenceFinding>), Error>
where
    R: Fn(&Path) -> Option<PathBuf>,
{
    let mut findings = Vec::new();
    let mut checked = 0;
    for manifest in manifests {
        let workspace = workspace_root(manifest, workspaces);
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
            let Some(provider) = catalog.dependency(dependency, directory, roots)? else {
                continue;
            };
            let package_name = dependency.package.as_deref().unwrap_or(&dependency.key);
            let Some(&actual) = packages
                .get(&provider)
                .and_then(|names| names.get(package_name))
            else {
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
                findings.push(CoherenceFinding {
                    consumer: manifest.consumer.clone(),
                    manifest: manifest.display_path.clone(),
                    dependency: dependency.key.clone(),
                    package: package_name.to_string(),
                    required: required.to_string(),
                    actual: actual.to_string(),
                    reason: String::from("requirement does not accept current package version"),
                });
            }
        }
    }
    Ok((checked, findings))
}
