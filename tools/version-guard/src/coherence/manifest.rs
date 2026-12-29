use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};

use crate::error::Error;

use super::source::{ProviderId, ProviderRoots};
use super::toml::{dependency_specs_from_sections, section_flag, section_value, sections};

#[derive(Debug)]
pub(crate) struct ParsedManifest {
    pub(crate) consumer: String,
    pub(crate) display_path: String,
    pub(crate) path: PathBuf,
    pub(crate) is_root: bool,
    pub(crate) package_name: Option<String>,
    pub(crate) package_version: Option<String>,
    pub(crate) workspace_version: Option<String>,
    pub(crate) package_version_workspace: bool,
    pub(crate) publishable: bool,
    pub(crate) dependencies: Vec<DependencySpec>,
    pub(crate) workspace_dependencies: Vec<DependencySpec>,
}

#[derive(Debug, PartialEq, Eq)]
pub(crate) struct DependencySpec {
    pub(crate) key: String,
    pub(crate) package: Option<String>,
    pub(crate) version: Option<String>,
    pub(crate) path: Option<String>,
    pub(crate) git: Option<String>,
    pub(crate) registry: Option<String>,
    pub(crate) workspace: bool,
}

pub(super) type PackageIndex<'a> = BTreeMap<ProviderId, BTreeMap<&'a str, &'a str>>;
pub(super) type WorkspaceIndex<'a> = BTreeMap<&'a Path, Workspace<'a>>;

pub(super) struct Workspace<'a> {
    pub(super) directory: &'a Path,
    pub(super) version: Option<&'a str>,
    pub(super) dependencies: BTreeMap<&'a str, &'a DependencySpec>,
}

pub(crate) fn parse_manifest(path: &Path, atlas_root: &Path) -> Result<ParsedManifest, Error> {
    let text = fs::read_to_string(path).map_err(|source| Error::Manifest {
        path: path.display().to_string(),
        message: source.to_string(),
    })?;
    Ok(parse_manifest_content(&text, path, atlas_root))
}

/// Parse a manifest from in-memory content.
///
/// Used by the coherence scan to read manifests from an explicitly selected
/// revision. `path` is still the on-disk manifest path — it derives the
/// consumer and report path — but the parsed content comes from the caller.
pub(crate) fn parse_manifest_content(text: &str, path: &Path, atlas_root: &Path) -> ParsedManifest {
    let section = sections(text);
    let package_name = section_value(&section, "package", "name");
    let package_version_raw = section_value(&section, "package", "version");
    let package_version_workspace = section_flag(&section, "package", "version.workspace")
        || package_version_raw.as_deref() == Some("workspace = true");
    let package_version = package_version_raw.filter(|value| value != "workspace = true");
    let workspace_version = section_value(&section, "workspace.package", "version");
    let publish_raw = section_value(&section, "package", "publish");
    let publishable = !matches!(publish_raw.as_deref().map(str::trim), Some("false" | "[]"));
    let consumer = path
        .strip_prefix(atlas_root)
        .ok()
        .and_then(|p| p.components().nth(1))
        .map_or_else(
            || String::from("unknown"),
            |c| c.as_os_str().to_string_lossy().into_owned(),
        );
    // TOML creates the parent workspace table implicitly for any child table.
    let is_root = section
        .keys()
        .any(|name| name == "workspace" || name.starts_with("workspace."));
    let (dependencies, workspace_dependencies) = dependency_specs_from_sections(&section);
    ParsedManifest {
        consumer,
        display_path: path
            .strip_prefix(atlas_root)
            .unwrap_or(path)
            .display()
            .to_string()
            .replace('\\', "/"),
        path: path.to_path_buf(),
        is_root,
        package_name,
        package_version,
        workspace_version,
        package_version_workspace,
        publishable,
        dependencies,
        workspace_dependencies,
    }
}

/// Index every package the stack declares, by member and name.
///
/// Two members may declare a package with the same name -- every member
/// carries an `xtask`, and their versions drift -- so a name alone does not
/// identify a package. The member does, and a dependency names its member
/// through the source it resolves against. Within one member a name still
/// identifies one package, so two versions of it there is a real defect.
pub(super) fn package_index<'a, R>(
    manifests: &'a [ParsedManifest],
    workspaces: &WorkspaceIndex<'a>,
    roots: &ProviderRoots<R>,
) -> Result<PackageIndex<'a>, Error>
where
    R: Fn(&Path) -> Option<PathBuf>,
{
    let mut index = PackageIndex::new();
    for manifest in manifests {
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
        if let Some(version) = version {
            // Manifest paths identify their registered tree even when their
            // contents came from an explicitly selected commit.
            let provider = roots
                .owner(&manifest.path)?
                .ok_or_else(|| Error::Manifest {
                    path: manifest.display_path.clone(),
                    message: String::from("package is outside registered providers"),
                })?;
            let existing = index
                .entry(provider)
                .or_default()
                .entry(name)
                .or_insert(version);
            if *existing != version {
                return Err(Error::Manifest {
                    path: manifest.display_path.clone(),
                    message: format!(
                        "member `{}` declares package `{name}` at versions {existing} and {version}",
                        manifest.consumer
                    ),
                });
            }
        }
    }
    Ok(index)
}

pub(super) fn workspace_index(manifests: &[ParsedManifest]) -> WorkspaceIndex<'_> {
    let mut result = WorkspaceIndex::new();
    for manifest in manifests {
        if manifest.is_root
            && let Some(directory) = manifest.path.parent()
        {
            result.insert(
                directory,
                Workspace {
                    directory,
                    version: manifest.workspace_version.as_deref(),
                    dependencies: manifest
                        .workspace_dependencies
                        .iter()
                        .map(|dependency| (dependency.key.as_str(), dependency))
                        .collect(),
                },
            );
        }
    }
    result
}

pub(super) fn workspace_root<'a, 'm>(
    manifest: &ParsedManifest,
    workspaces: &'a WorkspaceIndex<'m>,
) -> Option<&'a Workspace<'m>> {
    manifest
        .path
        .parent()?
        .ancestors()
        .find_map(|directory| workspaces.get(directory))
}
