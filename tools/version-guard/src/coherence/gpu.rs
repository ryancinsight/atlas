//! Check the resolved GPU ABI across otherwise independent Cargo workspaces.

use std::collections::BTreeMap;
use std::path::Path;

use semver::{Version, VersionReq};
use serde::Deserialize;

use super::manifest::ParsedManifest;
use super::{CoherenceFinding, Error};

#[derive(Deserialize)]
struct Lock<'a> {
    #[serde(default, borrow)]
    package: Vec<Package<'a>>,
}

#[derive(Deserialize)]
struct Package<'a> {
    name: &'a str,
    version: &'a str,
}

fn tracked(package: &str) -> bool {
    matches!(package, "wgpu" | "hephaestus-core" | "hephaestus-wgpu")
}

/// Cargo's leftmost nonzero version component identifies a compatible line.
fn line(version: &Version) -> (u64, u64, u64) {
    match (version.major, version.minor) {
        (0, 0) => (0, 0, version.patch),
        (0, minor) => (0, minor, 0),
        (major, _) => (major, 0, 0),
    }
}

#[derive(Default)]
pub(super) struct GpuStack {
    // Package -> relative member directory -> every version in that root lock.
    packages: BTreeMap<String, BTreeMap<String, Vec<Version>>>,
}

impl GpuStack {
    pub(super) fn read_lock(&mut self, path: &Path, root: &Path, text: &str) -> Result<(), Error> {
        let relative = path.strip_prefix(root).unwrap_or(path);
        let member = relative
            .parent()
            .unwrap_or(Path::new(""))
            .to_string_lossy()
            .replace('\\', "/");
        let error = |message: String| Error::Manifest {
            path: relative.display().to_string(),
            message,
        };
        let lock: Lock = toml::from_str(text).map_err(|e| error(e.to_string()))?;
        for package in lock.package.into_iter().filter(|pkg| tracked(pkg.name)) {
            let version = Version::parse(package.version).map_err(|e| error(e.to_string()))?;
            self.packages
                .entry(package.name.to_owned())
                .or_default()
                .entry(member.clone())
                .or_default()
                .push(version);
        }
        Ok(())
    }

    pub(super) fn check(
        &self,
        manifests: &[ParsedManifest],
        findings: &mut Vec<CoherenceFinding>,
    ) -> Result<(), Error> {
        for (name, members) in &self.packages {
            // Prefer the backend owner's selection. Partial remote scans can
            // still detect conflicts between the members they did measure.
            let Some(reference) = members
                .get("repos/hephaestus")
                .or_else(|| members.values().next())
                .and_then(|versions| versions.first())
            else {
                continue;
            };
            let (major, minor, patch) = line(reference);
            for (member, versions) in members {
                for version in versions.iter().filter(|v| line(v) != line(reference)) {
                    findings.push(CoherenceFinding {
                        consumer: member.rsplit('/').next().unwrap_or(member).to_owned(),
                        manifest: format!("{member}/Cargo.lock"),
                        dependency: name.clone(),
                        package: name.clone(),
                        required: format!("^{major}.{minor}.{patch}"),
                        actual: version.to_string(),
                        reason: format!(
                            "GPU compatibility line differs from the stack selection {reference}"
                        ),
                    });
                }
            }
        }
        // Check declarations too: an edited registry pin must fail even before
        // someone refreshes its lock. Inherited specs are checked at their owner.
        for manifest in manifests {
            for dep in manifest
                .workspace_dependencies
                .iter()
                .chain(&manifest.dependencies)
            {
                let name = dep.package.as_deref().unwrap_or(&dep.key);
                let Some(required) = dep.version.as_deref().filter(|_| tracked(name)) else {
                    continue;
                };
                let req = VersionReq::parse(required).map_err(|e| Error::Manifest {
                    path: manifest.display_path.clone(),
                    message: e.to_string(),
                })?;
                let member = format!("repos/{}", manifest.consumer);
                let members = self.packages.get(name);
                let versions = members
                    .and_then(|m| m.get(&member).or_else(|| m.get("repos/hephaestus")))
                    .map_or(&[][..], Vec::as_slice);
                if !versions.iter().any(|v| req.matches(v)) {
                    findings.push(CoherenceFinding {
                        consumer: manifest.consumer.clone(),
                        manifest: manifest.display_path.clone(),
                        dependency: dep.key.clone(),
                        package: name.to_owned(),
                        required: required.to_owned(),
                        actual: if versions.is_empty() {
                            "no locked version".into()
                        } else {
                            versions
                                .iter()
                                .map(ToString::to_string)
                                .collect::<Vec<_>>()
                                .join(", ")
                        },
                        reason: "GPU requirement has no matching locked stack version".to_owned(),
                    });
                }
            }
        }
        Ok(())
    }
}
