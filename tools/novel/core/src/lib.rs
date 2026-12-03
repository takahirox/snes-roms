mod edit;
mod graph;
mod preview;
mod project;

pub use edit::*;
pub use graph::*;
pub use preview::*;
pub use project::*;

use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

pub type Result<T> = std::result::Result<T, String>;

#[derive(Clone, Debug, Deserialize, Eq, Ord, PartialEq, PartialOrd, Serialize)]
pub struct Location {
    pub file: String,
    pub line: usize,
}

#[derive(Clone, Debug, Eq, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Severity {
    Error,
    Warning,
}

#[derive(Clone, Debug, Serialize)]
pub struct Diagnostic {
    pub at: Location,
    pub severity: Severity,
    pub code: &'static str,
    pub message: String,
}

#[derive(Clone, Debug, Serialize)]
pub struct Condition {
    pub flag: String,
    pub negated: bool,
    pub global: bool,
}

#[derive(Clone, Debug, Serialize)]
pub struct OptionLine {
    pub at: Location,
    pub source_text: String,
    pub text: String,
    pub target: String,
    pub conditions: Vec<Condition>,
    pub answers: Vec<String>,
    pub default: bool,
}

#[derive(Clone, Debug, Serialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum Op {
    Text {
        text: String,
    },
    Gap,
    Page,
    Chapter {
        title: String,
    },
    Jump {
        target: String,
        condition: Option<Condition>,
    },
    Flag {
        flag: String,
        global: bool,
        set: bool,
    },
    Choice {
        inline: bool,
        options: Vec<OptionLine>,
    },
    Ask {
        question: String,
        options: Vec<OptionLine>,
    },
    Background {
        name: String,
        transition: String,
        timing: Option<u32>,
        keep_text: bool,
        path: Option<String>,
        fill: Option<[u8; 3]>,
    },
    Figure {
        slot: String,
        x: u16,
        name: Option<String>,
        color: String,
        tint: [u8; 3],
        opacity: u8,
        path: Option<String>,
    },
    ClearFigures,
    Cue {
        channel: String,
        value: String,
        persistent: bool,
    },
    Effect {
        cue: String,
        change: Option<EffectChange>,
    },
    End {
        id: String,
    },
    Title,
    Unknown,
}

#[derive(Clone, Debug, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum EffectChange {
    Darken(bool),
    BlankDisplay,
}

#[derive(Clone, Debug, Serialize)]
pub struct Instruction {
    pub at: Location,
    pub op: Op,
}

#[derive(Clone, Debug, Serialize)]
pub struct Label {
    pub name: String,
    pub at: Location,
    pub instruction: usize,
}

#[derive(Clone, Debug, Serialize)]
pub struct Ending {
    pub at: Location,
    pub title: String,
    pub flags: Vec<String>,
}

#[derive(Clone, Debug, Serialize)]
pub struct Asset {
    pub kind: String,
    pub name: String,
    pub path: Option<String>,
}

#[derive(Clone, Debug, Serialize)]
pub struct Command {
    pub name: &'static str,
    pub syntax: &'static str,
    pub template: &'static str,
    pub asset_kind: Option<&'static str>,
}

#[derive(Clone, Debug, Serialize)]
pub struct Layout {
    pub screen_width: u16,
    pub screen_height: u16,
    pub picture_y: u16,
    pub picture_height: u16,
    pub text_x: u16,
    pub text_y: u16,
    pub choice_x: u16,
    pub choice_letter_x: u16,
    pub text_width: u16,
    pub choice_width: u16,
    pub glyph_size: u16,
    pub line_height: u16,
    pub gap_height: u16,
    pub page_lines: usize,
    /// Option lines are this far apart, on a grid of `choice_phase` mod 8 px under `text_y` (on an empty page
    /// its line nearest the top, which may be above `text_y`), and end by `choice_height`.
    pub choice_line_height: u16,
    pub choice_phase: u16,
    pub choice_height: u16,
    pub name_max: usize,
    pub default_names: Vec<String>,
    pub figure_height: u16,
    pub figure_width: u16,
    pub initial_background: &'static str,
}

#[derive(Default, Debug, Serialize)]
pub struct Program {
    pub files: Vec<String>,
    pub labels: Vec<Label>,
    pub instructions: Vec<Instruction>,
    pub entries: Vec<String>,
    pub readonly_entries: Vec<String>,
    pub endings: BTreeMap<String, Ending>,
    pub assets: Vec<Asset>,
    pub diagnostics: Vec<Diagnostic>,
}

impl Program {
    pub fn label(&self, name: &str) -> Option<&Label> {
        self.labels.iter().find(|label| label.name == name)
    }

    pub fn error(&mut self, at: &Location, code: &'static str, message: impl Into<String>) {
        self.report(at, Severity::Error, code, message);
    }

    pub fn warn(&mut self, at: &Location, code: &'static str, message: impl Into<String>) {
        self.report(at, Severity::Warning, code, message);
    }

    fn report(
        &mut self,
        at: &Location,
        severity: Severity,
        code: &'static str,
        message: impl Into<String>,
    ) {
        self.diagnostics.push(Diagnostic {
            at: at.clone(),
            severity,
            code,
            message: message.into(),
        });
    }
}

pub trait Format {
    fn name(&self) -> &'static str;
    fn layout(&self) -> Layout;
    fn commands(&self) -> Vec<Command>;
    fn accept_path(&self, path: &str) -> bool;
    fn new_source(&self) -> (&'static str, &'static str);
    fn parse(&self, project: &Project) -> Program;
    fn wrap(&self, text: &str, width: u16, names: &[String]) -> Result<Vec<String>>;
    fn width(&self, text: &str, names: &[String]) -> u16;
    fn substitute(&self, text: &str, names: &[String]) -> String;
    fn normalize_answer(&self, answer: &str) -> String;
    fn validate_answer(&self, answer: &str) -> Result<()>;
    fn option_line(
        &self,
        original: &str,
        mode: OptionMode,
        text: &str,
        target: &str,
    ) -> Result<String>;
}

#[derive(Clone, Copy)]
pub enum OptionMode {
    Choice,
    Answer,
}

pub fn analyze(format: &dyn Format, project: &Project) -> (Program, Graph) {
    let mut program = format.parse(project);
    let graph = build_graph(&mut program);
    program
        .diagnostics
        .sort_by(|a, b| a.at.cmp(&b.at).then(a.code.cmp(b.code)));
    (program, graph)
}

#[derive(Serialize)]
pub struct Validation<'a> {
    pub format: &'static str,
    pub revision: String,
    pub diagnostics: &'a [Diagnostic],
}

pub fn validation<'a>(
    format: &dyn Format,
    project: &Project,
    program: &'a Program,
) -> Result<Validation<'a>> {
    Ok(Validation {
        format: format.name(),
        revision: project.revision()?,
        diagnostics: &program.diagnostics,
    })
}
