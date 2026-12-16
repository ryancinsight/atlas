use std::borrow::Cow;
use std::collections::BTreeMap;

use super::manifest::DependencySpec;

mod lex;

use lex::{inline_fields, logical_lines};

type Sections<'a> = BTreeMap<Cow<'a, str>, BTreeMap<Cow<'a, str>, Cow<'a, str>>>;

pub(super) fn sections(text: &str) -> Sections<'_> {
    let mut result = Sections::new();
    let mut current = Cow::Borrowed("");
    for line in logical_lines(text) {
        if line.starts_with('[') && line.ends_with(']') {
            current = match line {
                Cow::Borrowed(line) => Cow::Borrowed(section_name(line)),
                Cow::Owned(line) => Cow::Owned(section_name(&line).to_owned()),
            };
            // Keep empty workspace headers, which still establish ownership.
            result.entry(current.clone()).or_default();
        } else if (is_dependency_table(&current)
            || matches!(current.as_ref(), "package" | "workspace.package"))
            && let Some((key, value)) = assignment(line)
        {
            result
                .entry(current.clone())
                .or_default()
                .insert(key, value);
        }
    }
    result
}

fn section_name(line: &str) -> &str {
    line[1..line.len() - 1].trim()
}

fn assignment(line: Cow<'_, str>) -> Option<(Cow<'_, str>, Cow<'_, str>)> {
    fn parts(line: &str) -> Option<(&str, &str)> {
        let (key, value) = line.split_once('=')?;
        Some((key.trim().trim_matches('"'), value.trim()))
    }
    match line {
        Cow::Borrowed(line) => {
            parts(line).map(|(key, value)| (Cow::Borrowed(key), Cow::Borrowed(value)))
        }
        Cow::Owned(line) => parts(&line)
            .map(|(key, value)| (Cow::Owned(key.to_owned()), Cow::Owned(value.to_owned()))),
    }
}

pub(super) fn section_value(sections: &Sections<'_>, section: &str, key: &str) -> Option<String> {
    let value = sections.get(section)?.get(key)?;
    Some(parse_string(value).unwrap_or(value).to_owned())
}

pub(super) fn section_flag(sections: &Sections<'_>, section: &str, key: &str) -> bool {
    sections
        .get(section)
        .and_then(|entries| entries.get(key))
        .is_some_and(|value| value == "true")
}

fn is_dependency_table(section: &str) -> bool {
    section.ends_with(".dependencies")
        || section.ends_with(".dev-dependencies")
        || section.ends_with(".build-dependencies")
        || matches!(
            section,
            "dependencies" | "dev-dependencies" | "build-dependencies"
        )
}

pub(super) fn dependency_specs_from_sections(
    sections: &Sections<'_>,
) -> (Vec<DependencySpec>, Vec<DependencySpec>) {
    let (mut dependencies, mut workspace) = (Vec::new(), Vec::new());
    for (section, entries) in sections {
        if !is_dependency_table(section) {
            continue;
        }
        let target = if section == "workspace.dependencies" {
            &mut workspace
        } else {
            &mut dependencies
        };
        target.extend(entries.iter().map(|(key, value)| dependency(key, value)));
    }
    (dependencies, workspace)
}

fn dependency(key: &str, value: &str) -> DependencySpec {
    let (key, dotted_workspace) = key
        .strip_suffix(".workspace")
        .map_or((key, false), |base| (base, true));
    let mut spec = DependencySpec {
        key: key.to_owned(),
        package: None,
        version: parse_string(value).map(str::to_owned),
        path: None,
        git: None,
        workspace: dotted_workspace,
    };
    if let Some(inner) = value
        .strip_prefix('{')
        .and_then(|value| value.strip_suffix('}'))
    {
        for (key, value) in inline_fields(inner) {
            let target = match key {
                "package" => &mut spec.package,
                "version" => &mut spec.version,
                "path" => &mut spec.path,
                "git" => &mut spec.git,
                "workspace" => {
                    spec.workspace = dotted_workspace || value == "true";
                    continue;
                }
                _ => continue,
            };
            *target = parse_string(value).map(str::to_owned);
        }
    }
    spec
}

fn parse_string(value: &str) -> Option<&str> {
    let quote = value.chars().next()?;
    if !matches!(quote, '"' | '\'') {
        return None;
    }
    value[1..].split_once(quote).map(|(text, _)| text)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn package_alias_is_parsed_from_inline_table() {
        let sections = sections(
            "[workspace.dependencies]\nmnemosyne = { package = \"mnemosyne-memory\", version = \"0.6.0\", git = \"https://example.invalid/mnemosyne\" }\n",
        );
        let (_, deps) = dependency_specs_from_sections(&sections);
        assert_eq!(deps[0].package.as_deref(), Some("mnemosyne-memory"));
        assert_eq!(deps[0].version.as_deref(), Some("0.6.0"));
        assert_eq!(
            deps[0].git.as_deref(),
            Some("https://example.invalid/mnemosyne")
        );
    }

    #[test]
    fn dotted_workspace_inheritance_and_multiline_table_are_parsed() {
        let sections = sections(
            "[package]\nversion.workspace = true\n[dependencies]\nprovider.workspace = true\nprovider = {\n  path = \"../provider\",\n  package = \"provider-core\",\n  version = \"0.1.0\"\n}\n",
        );
        assert!(section_flag(&sections, "package", "version.workspace"));
        let (deps, _) = dependency_specs_from_sections(&sections);
        assert_eq!(deps.len(), 2);
        assert_eq!(deps[0].key, "provider");
        assert!(deps.iter().any(|dep| {
            dep.package.as_deref() == Some("provider-core")
                && dep.version.as_deref() == Some("0.1.0")
                && dep.path.as_deref() == Some("../provider")
        }));
    }

    #[test]
    fn version_only_name_collision_is_not_first_party() {
        let sections = sections("[dependencies]\nprovider = \"0.1.0\"\n");
        let (deps, _) = dependency_specs_from_sections(&sections);
        assert!(deps[0].path.is_none() && deps[0].git.is_none());
    }

    #[test]
    fn quoted_delimiters_do_not_hide_dependency_fields_or_following_sections() {
        let sections = sections(
            "[package]\ndescription = \"An example with an opening {\"\n\
             [dependencies]\n\
             provider = { path = '../provider,{local}', features = [\"one\", \"two\"], version = \"0.1.0\" } # ignore {\n\
             [build-dependencies]\n\
             builder = { git = \"https://example.invalid/kit#tag\", version = \"1.2.3\" }\n",
        );
        let (deps, _) = dependency_specs_from_sections(&sections);
        assert_eq!(deps.len(), 2);
        assert_eq!(
            deps[0].git.as_deref(),
            Some("https://example.invalid/kit#tag")
        );
        assert_eq!(deps[1].path.as_deref(), Some("../provider,{local}"));
        assert_eq!(deps[1].version.as_deref(), Some("0.1.0"));
    }
}
