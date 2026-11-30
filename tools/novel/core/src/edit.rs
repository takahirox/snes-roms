use crate::{Format, Location, Op, OptionMode, Project, Result, Severity, analyze};
use serde::Deserialize;
use similar::TextDiff;
use std::borrow::Cow;

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
pub enum Edit {
    ReplaceLine {
        at: Location,
        expect: String,
        text: String,
    },
    EditOption {
        at: Location,
        expect: String,
        text: String,
        target: String,
    },
}

pub fn source_lines(mut source: &str) -> impl Iterator<Item = (&str, &str)> {
    std::iter::from_fn(move || {
        if source.is_empty() {
            return None;
        }
        if let Some(end) = source.find(['\r', '\n']) {
            let (content, rest) = source.split_at(end);
            let (ending, remainder) = rest.split_at(if rest.starts_with("\r\n") { 2 } else { 1 });
            source = remainder;
            Some((content, ending))
        } else {
            Some((std::mem::take(&mut source), ""))
        }
    })
}

pub fn update_text(original: &str, edited: &str) -> String {
    let edited = if edited.contains('\r') {
        Cow::Owned(edited.replace("\r\n", "\n").replace('\r', "\n"))
    } else {
        Cow::Borrowed(edited)
    };
    let normalized = original.replace("\r\n", "\n").replace('\r', "\n");
    if edited == normalized {
        return original.to_owned();
    }
    let endings: Vec<_> = source_lines(original).map(|(_, ending)| ending).collect();
    let preferred = endings
        .iter()
        .copied()
        .find(|ending| !ending.is_empty())
        .unwrap_or("\n");
    let revised: Vec<_> = source_lines(&edited).collect();
    let diff = TextDiff::from_lines(normalized.as_str(), edited.as_ref());
    let mut output = String::new();
    for operation in diff.ops() {
        let old = operation.old_range();
        for (offset, index) in operation.new_range().enumerate() {
            let (content, ending) = revised[index];
            output.push_str(content);
            if !ending.is_empty() {
                let ending = (offset < old.len())
                    .then(|| endings[old.start + offset])
                    .filter(|ending| !ending.is_empty())
                    .unwrap_or(preferred);
                output.push_str(ending);
            }
        }
    }
    output
}

pub fn apply_edit(format: &dyn Format, project: &mut Project, edit: Edit) -> Result<()> {
    edit_source(format, project, edit, false)
}

/// Reject a structured option edit that introduces a new graph or parser error.
pub fn apply_graph_checked_edit(
    format: &dyn Format,
    project: &mut Project,
    edit: Edit,
) -> Result<()> {
    edit_source(format, project, edit, true)
}

fn edit_source(
    format: &dyn Format,
    project: &mut Project,
    edit: Edit,
    check_graph: bool,
) -> Result<()> {
    let (at, expect) = match &edit {
        Edit::ReplaceLine { at, expect, .. } | Edit::EditOption { at, expect, .. } => (at, expect),
    };
    let option_edit = matches!(edit, Edit::EditOption { .. });
    let inspect = |project: &Project| {
        if check_graph && option_edit {
            analyze(format, project).0
        } else {
            format.parse(project)
        }
    };
    let program = inspect(project);
    if !program.files.contains(&at.file) {
        return Err(format!("{} is not a scenario file", at.file));
    }
    let source = project.text(&at.file)?;
    let mut lines: Vec<_> = source_lines(source).collect();
    let index = at
        .line
        .checked_sub(1)
        .filter(|&index| index < lines.len())
        .ok_or_else(|| format!("{}:{} does not exist", at.file, at.line))?;
    let (original, ending) = lines[index];
    if original != expect {
        return Err(format!(
            "Conflict at {}:{} (line changed)",
            at.file, at.line
        ));
    }
    let new = match &edit {
        Edit::ReplaceLine { text, .. } => text.clone(),
        Edit::EditOption { text, target, .. } => {
            if program
                .labels
                .iter()
                .filter(|label| label.name == *target)
                .count()
                != 1
            {
                return Err(format!("Undefined or ambiguous target {target:?}"));
            }
            let mode = program
                .instructions
                .iter()
                .find_map(|instruction| match &instruction.op {
                    Op::Choice { options, .. } if options.iter().any(|option| option.at == *at) => {
                        Some(OptionMode::Choice)
                    }
                    Op::Ask { options, .. } if options.iter().any(|option| option.at == *at) => {
                        Some(OptionMode::Answer)
                    }
                    _ => None,
                })
                .ok_or("Select a parsed choice or answer line")?;
            format.option_line(original, mode, text, target)?
        }
    };
    if new.contains(['\n', '\r']) {
        return Err("A structured line edit must stay on one line".into());
    }
    lines[index] = (&new, ending);
    let edited = lines
        .into_iter()
        .flat_map(|(line, ending)| [line, ending])
        .collect();
    let file = at.file.clone();
    let before = option_edit.then(|| source.to_owned());
    project.replace_text(&file, edited)?;
    if let Some(before) = before {
        let after = inspect(project);
        if let Some(error) = after.diagnostics.iter().find(|d| {
            d.severity == Severity::Error
                && !program.diagnostics.iter().any(|previous| {
                    previous.severity == Severity::Error
                        && previous.code == d.code
                        && previous.at == d.at
                        && previous.message == d.message
                })
        }) {
            project.replace_text(&file, before)?;
            return Err(error.message.clone());
        }
    }
    Ok(())
}

pub fn diff_text(path: &str, old: &str, new: &str) -> String {
    if old == new {
        return String::new();
    }
    TextDiff::from_lines(old, new)
        .unified_diff()
        .header(&format!("a/{path}"), &format!("b/{path}"))
        .to_string()
}

impl Edit {
    pub fn location(&self) -> &Location {
        match self {
            Self::ReplaceLine { at, .. } | Self::EditOption { at, .. } => at,
        }
    }
}
