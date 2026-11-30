use clap::{Parser, Subcommand};
use novel_core::{
    Action, Edit, Format, MAX_FILE_BYTES, Preview, PreviewConfig, Project, Severity, analyze,
    apply_edit, diff_text, json, render_svg, safe_path, validation,
};
use serde::{Serialize, de::DeserializeOwned};
use std::{
    collections::BTreeSet,
    fs,
    io::{self, Read, Write},
    path::{Path, PathBuf},
};
use yonaki_novel_format::Yonaki;

#[derive(Parser)]
#[command(about = "Validate, edit and preview local sound novel scenarios.")]
struct Cli {
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand)]
enum Command {
    /// Report source diagnostics and a content revision as JSON.
    Validate { project: PathBuf },
    /// Export the scene graph as JSON.
    Graph { project: PathBuf },
    /// Run an optional JSON preview trace and print the resulting frames.
    Preview {
        project: PathBuf,
        #[arg(long)]
        trace: Option<PathBuf>,
    },
    /// Render the last preview frame to a standalone SVG.
    Render {
        project: PathBuf,
        output: PathBuf,
        #[arg(long)]
        trace: Option<PathBuf>,
    },
    /// Apply a JSON array of line edits, writing only to a new ZIP.
    #[command(group(clap::ArgGroup::new("destination").required(true).args(["dry_run", "output"])))]
    Edit {
        project: PathBuf,
        edits: PathBuf,
        #[arg(long)]
        dry_run: bool,
        #[arg(long)]
        output: Option<PathBuf>,
    },
    /// Report changes between two projects.
    Diff { before: PathBuf, after: PathBuf },
    /// Write a project ZIP, or extract one project file into a new path.
    Export {
        project: PathBuf,
        output: PathBuf,
        #[arg(long)]
        file: Option<String>,
    },
}

#[derive(Default, serde::Deserialize)]
#[serde(default, deny_unknown_fields)]
struct Trace {
    #[serde(flatten)]
    config: PreviewConfig,
    actions: Vec<Action>,
}

type Result<T> = std::result::Result<T, Failure>;

struct Failure {
    code: u8,
    message: String,
}

impl Failure {
    fn invalid(message: impl Into<String>) -> Self {
        Self {
            code: 2,
            message: message.into(),
        }
    }
}

impl From<String> for Failure {
    fn from(message: String) -> Self {
        Self::invalid(message)
    }
}

impl From<io::Error> for Failure {
    fn from(error: io::Error) -> Self {
        Self {
            code: if error.kind() == io::ErrorKind::AlreadyExists {
                4
            } else {
                3
            },
            message: error.to_string(),
        }
    }
}

fn bounded(path: &Path, limit: usize) -> Result<Vec<u8>> {
    let mut data = Vec::new();
    fs::File::open(path)?
        .take(limit as u64 + 1)
        .read_to_end(&mut data)?;
    if data.len() > limit {
        return Err(Failure::invalid(format!(
            "{} exceeds the input size limit",
            path.display()
        )));
    }
    Ok(data)
}

fn read_json<T: DeserializeOwned>(path: &Path) -> Result<T> {
    serde_json::from_slice(&bounded(path, MAX_FILE_BYTES)?)
        .map_err(|e| Failure::invalid(format!("{}: {e}", path.display())))
}

fn load(format: &dyn Format, path: &Path) -> Result<Project> {
    let meta = fs::symlink_metadata(path)?;
    if meta.is_dir() {
        let mut project = Project::default();
        directory(format, path, path, &mut project)?;
        return Ok(project);
    }
    if !meta.is_file() {
        return Err(Failure::invalid("Choose a regular file or directory"));
    }
    let name = path
        .file_name()
        .and_then(|name| name.to_str())
        .ok_or_else(|| Failure::invalid("Invalid file name"))?;
    if name.to_ascii_lowercase().ends_with(".zip") {
        return Ok(Project::from_zip(
            format,
            &bounded(path, novel_core::MAX_PROJECT_BYTES + 4 * 1024 * 1024)?,
        )?);
    }
    let mut project = Project::default();
    if !format.accept_path(name) {
        return Err(Failure::invalid(
            "Choose a scenario text file, project directory or ZIP",
        ));
    }
    project.insert(name.into(), bounded(path, MAX_FILE_BYTES)?)?;
    Ok(project)
}

fn directory(format: &dyn Format, root: &Path, dir: &Path, project: &mut Project) -> Result<()> {
    for entry in fs::read_dir(dir)? {
        let entry = entry?;
        let kind = entry.file_type()?;
        if entry.file_name().to_string_lossy().starts_with('.') {
            continue;
        }
        let path = entry.path();
        if kind.is_dir() {
            directory(format, root, &path, project)?;
        } else if kind.is_file() {
            let relative = path.strip_prefix(root).expect("walked inside root");
            let name = relative
                .iter()
                .map(|part| part.to_str())
                .collect::<Option<Vec<_>>>()
                .ok_or_else(|| Failure::invalid("Project path is not UTF-8"))?
                .join("/");
            if safe_path(&name) && format.accept_path(&name) {
                project.insert(name, bounded(&path, MAX_FILE_BYTES)?)?;
            }
        }
    }
    Ok(())
}

fn write_new(path: &Path, bytes: &[u8]) -> Result<()> {
    let parent = path
        .parent()
        .filter(|path| !path.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    let mut file = tempfile::NamedTempFile::new_in(parent)?;
    file.write_all(bytes)?;
    file.as_file().sync_all()?;
    file.persist_noclobber(path).map_err(|error| error.error)?;
    Ok(())
}

fn output(value: &impl Serialize) -> Result<()> {
    io::stdout().lock().write_all(&json(value)?)?;
    Ok(())
}

#[derive(Serialize)]
struct Change<'a> {
    file: &'a str,
    kind: &'static str,
    patch: Option<String>,
}

fn changes<'a>(before: &'a Project, after: &'a Project) -> Vec<Change<'a>> {
    let paths: BTreeSet<_> = before.paths().chain(after.paths()).collect();
    paths
        .into_iter()
        .filter_map(|file| {
            let old = before.bytes(file);
            let new = after.bytes(file);
            if old == new {
                return None;
            }
            let kind = match (old, new) {
                (None, _) => "added",
                (_, None) => "removed",
                _ => "modified",
            };
            let text = |b: Option<&'a [u8]>| std::str::from_utf8(b.unwrap_or_default());
            let patch = if file.ends_with(".txt") || file.ends_with(".json") {
                text(old)
                    .ok()
                    .zip(text(new).ok())
                    .map(|(old, new)| diff_text(file, old, new))
            } else {
                None
            };
            Some(Change { file, kind, patch })
        })
        .collect()
}

fn trace(
    format: &dyn Format,
    program: &novel_core::Program,
    path: Option<&Path>,
    mut frame: impl FnMut(&novel_core::Frame) -> Result<()>,
) -> Result<Preview> {
    let trace = path
        .map(read_json::<Trace>)
        .transpose()?
        .unwrap_or_default();
    let mut preview = Preview::new(format, program, trace.config)?;
    frame(preview.frame())?;
    for action in trace.actions {
        preview.step(format, program, action)?;
        frame(preview.frame())?;
    }
    Ok(preview)
}

fn run(cli: Cli) -> Result<u8> {
    let format = Yonaki;
    match cli.command {
        Command::Validate { project } => {
            let project = load(&format, &project)?;
            let (program, _) = analyze(&format, &project);
            output(&validation(&format, &project, &program)?)?;
            return Ok(
                if program
                    .diagnostics
                    .iter()
                    .any(|d| d.severity == Severity::Error)
                {
                    2
                } else {
                    0
                },
            );
        }
        Command::Graph { project } => {
            let project = load(&format, &project)?;
            output(&analyze(&format, &project).1)?;
        }
        Command::Preview {
            project,
            trace: path,
        } => {
            let project = load(&format, &project)?;
            let program = format.parse(&project);
            let mut frames = Vec::new();
            trace(&format, &program, path.as_deref(), |frame| {
                frames.push(serde_json::to_value(frame).expect("serializable preview"));
                Ok(())
            })?;
            output(&frames)?;
        }
        Command::Render {
            project,
            output,
            trace: path,
        } => {
            let project = load(&format, &project)?;
            let program = format.parse(&project);
            let preview = trace(&format, &program, path.as_deref(), |_| Ok(()))?;
            let svg = render_svg(&format.layout(), preview.frame(), &project);
            write_new(&output, svg.as_bytes())?;
        }
        Command::Edit {
            project,
            edits,
            output: destination,
            ..
        } => {
            let mut project = load(&format, &project)?;
            let before_revision = project.revision()?;
            let edits = read_json::<Vec<Edit>>(&edits)?;
            let mut before = Project::default();
            for edit in &edits {
                let at = edit.location();
                if before.bytes(&at.file).is_none() {
                    before.insert(at.file.clone(), project.text(&at.file)?.as_bytes().to_vec())?;
                }
            }
            for edit in edits {
                apply_edit(&format, &mut project, edit).map_err(|message| {
                    let code = if message.starts_with("Conflict") {
                        4
                    } else {
                        2
                    };
                    Failure { code, message }
                })?;
            }
            let (program, _) = analyze(&format, &project);
            let failed = program
                .diagnostics
                .iter()
                .any(|d| d.severity == Severity::Error);
            output(&serde_json::json!({
                "before": before_revision,
                "after": project.revision()?,
                "changes": changes(&before, &project).into_iter().filter(|c| c.kind == "modified").collect::<Vec<_>>(),
                "diagnostics": program.diagnostics
            }))?;
            if failed {
                return Ok(2);
            }
            if let Some(destination) = destination {
                write_new(&destination, &project.to_zip()?)?;
            }
        }
        Command::Diff { before, after } => {
            let before = load(&format, &before)?;
            let after = load(&format, &after)?;
            output(&changes(&before, &after))?;
        }
        Command::Export {
            project,
            output,
            file,
        } => {
            let project = load(&format, &project)?;
            if let Some(file) = file {
                let bytes = project
                    .bytes(&file)
                    .ok_or_else(|| Failure::invalid(format!("No project file {file}")))?;
                write_new(&output, bytes)?;
            } else {
                write_new(&output, &project.to_zip()?)?;
            }
        }
    }
    Ok(0)
}

fn main() -> std::process::ExitCode {
    let code = match Cli::try_parse() {
        Ok(cli) => match run(cli) {
            Ok(code) => code,
            Err(error) => {
                eprintln!("{}", serde_json::json!({ "error": error.message }));
                error.code
            }
        },
        Err(error) if error.exit_code() == 0 => {
            let _ = error.print();
            0
        }
        Err(error) => {
            eprintln!("{}", serde_json::json!({ "error": error.to_string() }));
            2
        }
    };
    code.into()
}
