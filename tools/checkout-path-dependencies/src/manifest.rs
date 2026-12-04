use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Component, Path, PathBuf};

use toml::Value;

use crate::CheckoutError;

pub(super) struct ProviderRequirements {
    pub(super) destination: PathBuf,
    pub(super) providers: BTreeMap<String, BTreeSet<PathBuf>>,
}

pub(super) fn discover(
    manifest: &Path,
    destination: &Path,
) -> Result<ProviderRequirements, CheckoutError> {
    let manifest = canonical_file(manifest)?;
    let destination = canonical_directory(destination)?;
    let repository = manifest
        .parent()
        .ok_or_else(|| CheckoutError::InvalidPath {
            path: manifest.clone(),
            requirement: "inside a repository directory",
        })?;
    let contents = fs::read_to_string(&manifest).map_err(|source| CheckoutError::Io {
        path: manifest.clone(),
        source,
    })?;
    let document = toml::from_str::<Value>(&contents).map_err(|source| CheckoutError::Toml {
        path: manifest.clone(),
        source,
    })?;

    let mut providers = BTreeMap::<String, BTreeSet<PathBuf>>::new();

    visit_dependency_paths(&document, &mut |declared| {
        let dependency = normalize(&repository.join(declared));
        if dependency.starts_with(repository) {
            return Ok(());
        }
        let relative = dependency.strip_prefix(&destination).map_err(|_| {
            CheckoutError::ExternalPathOutsideDestination {
                dependency: dependency.clone(),
                destination: destination.clone(),
            }
        })?;
        let provider = relative
            .components()
            .next()
            .and_then(normal_component)
            .ok_or_else(|| CheckoutError::MissingProviderName(dependency.clone()))?;
        providers
            .entry(provider.to_owned())
            .or_default()
            .insert(dependency);
        Ok(())
    })?;

    Ok(ProviderRequirements {
        destination,
        providers,
    })
}

fn canonical_file(path: &Path) -> Result<PathBuf, CheckoutError> {
    let canonical = path.canonicalize().map_err(|source| CheckoutError::Io {
        path: path.to_path_buf(),
        source,
    })?;
    if canonical.is_file() {
        Ok(canonical)
    } else {
        Err(CheckoutError::InvalidPath {
            path: canonical,
            requirement: "a file",
        })
    }
}

fn canonical_directory(path: &Path) -> Result<PathBuf, CheckoutError> {
    let canonical = path.canonicalize().map_err(|source| CheckoutError::Io {
        path: path.to_path_buf(),
        source,
    })?;
    if canonical.is_dir() {
        Ok(canonical)
    } else {
        Err(CheckoutError::InvalidPath {
            path: canonical,
            requirement: "a directory",
        })
    }
}

fn visit_dependency_paths(
    value: &Value,
    visit: &mut impl FnMut(&str) -> Result<(), CheckoutError>,
) -> Result<(), CheckoutError> {
    let Some(table) = value.as_table() else {
        return Ok(());
    };

    for (key, child) in table {
        match key.as_str() {
            "dependencies" | "dev-dependencies" | "build-dependencies" | "replace" => {
                visit_section_paths(child, visit)?;
            }
            "patch" => {
                if let Some(sources) = child.as_table() {
                    for dependencies in sources.values() {
                        visit_section_paths(dependencies, visit)?;
                    }
                }
            }
            _ => visit_dependency_paths(child, visit)?,
        }
    }
    Ok(())
}

fn visit_section_paths(
    value: &Value,
    visit: &mut impl FnMut(&str) -> Result<(), CheckoutError>,
) -> Result<(), CheckoutError> {
    let Some(dependencies) = value.as_table() else {
        return Ok(());
    };
    for path in dependencies
        .values()
        .filter_map(Value::as_table)
        .filter_map(|specification| specification.get("path"))
        .filter_map(Value::as_str)
    {
        visit(path)?;
    }
    Ok(())
}

fn normalize(path: &Path) -> PathBuf {
    let mut normalized = PathBuf::new();
    for component in path.components() {
        match component {
            Component::CurDir => {}
            Component::ParentDir => {
                normalized.pop();
            }
            other => normalized.push(other.as_os_str()),
        }
    }
    normalized
}

fn normal_component(component: Component<'_>) -> Option<&str> {
    match component {
        Component::Normal(value) => value.to_str(),
        _ => None,
    }
}
