use crate::{Yonaki, asset_kind, is_script_name, layout};
use novel_core::{
    Asset, Condition, EffectChange, Ending, Format, Instruction, Label, Location, Op, OptionLine,
    OptionMode, Program, Project, Result, choice_can_fall_through, source_lines,
};
use serde::Deserialize;
use std::{
    collections::{BTreeMap, BTreeSet},
    ops::Range,
};

const ENTRIES: [&str; 3] = ["start", "omake", "opening"];
/// The title's demos, played in turn: `*demo`, `*demo2` .. `*demo9`.
const DEMOS: [&str; 9] = [
    "demo", "demo2", "demo3", "demo4", "demo5", "demo6", "demo7", "demo8", "demo9",
];
// tools/yonaki/script.py OPENING_BG: the title written on black, the one picture with an animation.
const ANIMATED_BG: [&str; 1] = ["title_ink"];

#[derive(Default, Deserialize)]
#[serde(default, deny_unknown_fields)]
struct AudioCatalog {
    bgm: Vec<String>,
    se: Vec<String>,
    amb: Vec<String>,
}

pub fn parse(project: &Project) -> Program {
    let mut parser = Parser::default();
    let mut scripts = Vec::new();
    let mut folders = BTreeSet::new();
    let mut loose = Vec::new();
    for path in project.paths() {
        let (parent, name) = path.rsplit_once('/').unwrap_or(("", path));
        match name {
            _ if is_script_name(name) && parent.rsplit('/').next() == Some("scenario") => {
                scripts.push(path);
                folders.insert(parent);
            }
            _ if is_script_name(name) => loose.push((parent, path)),
            _ => {}
        }
    }
    if scripts.is_empty()
        && let Some(depth) = loose
            .iter()
            .map(|(parent, _)| parent.split('/').count() + usize::from(!parent.is_empty()))
            .min()
    {
        for (parent, path) in loose {
            if parent.split('/').count() + usize::from(!parent.is_empty()) == depth {
                scripts.push(path);
                folders.insert(parent);
            }
        }
    }
    let project_at = location(scripts.first().copied().unwrap_or("(project)"), 1);
    if folders.len() > 1 {
        parser.program.error(
            &project_at,
            "multiple_scenarios",
            "Open one scenario directory at a time",
        );
    }
    match endings_path(project, scripts.first().copied()) {
        Ok(Some(path)) => parser.endings(project, path),
        Ok(None) => {}
        Err(error) => parser
            .program
            .error(&project_at, "ambiguous_endings", error),
    }
    parser.assets(project);
    parser.program.files = scripts.iter().map(|path| (*path).to_owned()).collect();
    for path in scripts {
        match project.text(path) {
            Ok(source) => parser.file(path, source),
            Err(error) => parser.program.error(&location(path, 1), "encoding", error),
        }
    }
    if !parser.has_endings {
        parser.resolve_partial_flag_scope();
    }
    let present = |names: &[&str]| -> Vec<String> {
        names
            .iter()
            .filter(|name| parser.labels.contains_key(**name))
            .map(|name| (*name).to_owned())
            .collect()
    };
    let demos = present(&DEMOS);
    parser.program.entries = [present(&ENTRIES), demos.clone()].concat();
    parser.program.readonly_entries = [vec!["opening".into()], demos].concat();
    if !parser.labels.contains_key("start") {
        parser
            .program
            .error(&project_at, "missing_start", "Add a *start label");
    }
    for (count, max, kind) in [
        (parser.globals.len(), 32, "global flags"),
        (parser.locals.len(), 512, "local flags"),
        (parser.chapters.len(), 255, "chapter titles"),
    ] {
        if count > max {
            parser.program.error(
                &project_at,
                "program_limit",
                format!("{count} {kind} (maximum {max})"),
            );
        }
    }
    if parser.seen_end && !parser.has_endings {
        parser.program.warn(
            &project_at,
            "endings_not_loaded",
            "Import endings.txt to check ending IDs and unlock flags",
        );
    }
    parser.check_palette_play();
    parser.program
}

pub fn endings_path<'a>(project: &'a Project, script: Option<&str>) -> Result<Option<&'a str>> {
    let script_parent = script
        .and_then(|path| path.rsplit_once('/'))
        .map_or("", |(parent, _)| parent);
    let endings_parent = script_parent.strip_suffix("/scenario").unwrap_or("");
    let preferred = if endings_parent.is_empty() {
        "endings.txt".into()
    } else {
        format!("{endings_parent}/endings.txt")
    };
    let candidates: Vec<_> = project
        .paths()
        .filter(|path| path.rsplit('/').next() == Some("endings.txt"))
        .collect();
    let endings_file = candidates
        .iter()
        .copied()
        .find(|path| *path == preferred)
        .or_else(|| (candidates.len() == 1).then(|| candidates[0]));
    if candidates.len() > 1 && endings_file.is_none() {
        return Err("Multiple endings.txt files match this scenario".into());
    }
    Ok(endings_file)
}

fn location(path: &str, line: usize) -> Location {
    Location {
        file: path.to_owned(),
        line,
    }
}

#[derive(Default)]
struct Parser {
    program: Program,
    labels: BTreeMap<String, Location>,
    inventory: BTreeMap<(String, String), Option<String>>,
    audio_catalog: bool,
    globals: BTreeSet<String>,
    locals: BTreeSet<String>,
    chapters: BTreeSet<String>,
    palette_plays: BTreeSet<usize>,
    has_endings: bool,
    seen_end: bool,
    blank: bool,
}

impl Parser {
    fn endings(&mut self, project: &Project, path: &str) {
        self.has_endings = true;
        let source = match project.text(path) {
            Ok(text) => text,
            Err(error) => {
                self.program.error(&location(path, 1), "encoding", error);
                return;
            }
        };
        for (index, (raw, _)) in source_lines(source).enumerate() {
            let line = raw.trim();
            if line.is_empty() || line.starts_with('#') {
                continue;
            }
            let at = location(path, index + 1);
            let (id, rest) = head(line);
            let (kind, rest) = head(rest);
            let (scenario, title) = head(rest);
            if title.is_empty() || !matches!(kind, "true" | "normal" | "bad") {
                self.program.error(
                    &at,
                    "ending_format",
                    "Expected ID true|normal|bad SCENARIO TITLE",
                );
                continue;
            }
            if self.program.endings.contains_key(id) {
                self.program
                    .error(&at, "duplicate_ending", format!("Duplicate ending {id}"));
                continue;
            }
            let flag = format!("cleared_{scenario}");
            self.globals.insert(flag.clone());
            let flags = if scenario != "main" || kind == "true" {
                vec![flag]
            } else {
                vec![]
            };
            let title = layout::normalize(title);
            self.check_text(&at, &title, 168, "ending title");
            self.program
                .endings
                .insert(id.to_owned(), Ending { at, flags, title });
        }
        let count = self.program.endings.len();
        if !(1..=32).contains(&count) {
            self.program.error(
                &location(path, 1),
                "ending_limit",
                "endings.txt must define 1–32 endings",
            );
        }
    }

    fn assets(&mut self, project: &Project) {
        let mut add = |kind: &str, name: &str, path| {
            self.inventory.insert((kind.into(), name.into()), path);
        };
        for name in ["black", "white", "title"].into_iter().chain(ANIMATED_BG) {
            add("bg", name, None);
        }
        for (kind, name) in [
            ("sil", "-"),
            ("bgm", "stop"),
            ("bgm", "fade"),
            ("amb", "off"),
        ] {
            add(kind, name, None);
        }
        let mut visuals = BTreeSet::new();
        for path in project.paths() {
            if let Some(kind) = asset_kind(path) {
                if let Err(err) = project.check_image(path) {
                    let subject = if kind == "bg" {
                        "background"
                    } else {
                        "silhouette"
                    };
                    self.program.warn(
                        &location(path, 1),
                        "unreadable_image",
                        format!("Cannot read {subject} image {path}: {err}"),
                    );
                    continue;
                }
                let name = path
                    .rsplit('/')
                    .next()
                    .unwrap_or(path)
                    .rsplit_once('.')
                    .map_or("", |(name, _)| name);
                if !visuals.insert((kind, name)) {
                    self.program.warn(
                        &location(path, 1),
                        "duplicate_asset",
                        format!("Multiple {kind} images named {name}"),
                    );
                    continue;
                }
                add(kind, name, Some(path.to_owned()));
            } else if path.rsplit('/').next() == Some("novel-assets.json") {
                if self.audio_catalog {
                    self.program.warn(
                        &location(path, 1),
                        "duplicate_catalog",
                        "Only the first valid audio catalog is used",
                    );
                    continue;
                }
                let catalog = project.text(path).and_then(|text| {
                    serde_json::from_str::<AudioCatalog>(text).map_err(|e| e.to_string())
                });
                match catalog {
                    Ok(c) => {
                        self.audio_catalog = true;
                        for (kind, names) in [("bgm", c.bgm), ("se", c.se), ("amb", c.amb)] {
                            for name in names {
                                add(kind, &name, None);
                            }
                        }
                    }
                    Err(err) => self.program.error(&location(path, 1), "asset_catalog", err),
                }
            }
        }
        self.program.assets = self
            .inventory
            .iter()
            .map(|((kind, name), path)| Asset {
                kind: kind.clone(),
                name: name.clone(),
                path: path.clone(),
            })
            .collect();
    }

    fn emit(&mut self, at: Location, op: Op) {
        self.program.instructions.push(Instruction { at, op });
    }

    fn file(&mut self, path: &str, source: &str) {
        let mut lines = source_lines(source)
            .map(|(line, _)| line)
            .enumerate()
            .peekable();
        if self.program.instructions.is_empty() && self.program.labels.is_empty() {
            self.blank = true;
        }
        while let Some((index, raw)) = lines.next() {
            let at = location(path, index + 1);
            let line = raw.trim();
            if line.is_empty() {
                if !self.blank {
                    self.emit(at, Op::Gap);
                }
                self.blank = true;
                continue;
            }
            if line.starts_with('#') {
                continue;
            }
            self.blank = false;
            if let Some(name) = line.strip_prefix('*') {
                self.label(at, name.trim());
                self.blank = true;
                continue;
            }
            let op = if let Some(command) = line.strip_prefix('@') {
                let (cmd, args) = head(command.trim());
                match cmd {
                    "choice" | "ask" => {
                        let answers = cmd == "ask";
                        let options = std::iter::from_fn(|| {
                            lines.next_if(|(_, raw)| raw.trim_start().starts_with('>'))
                        });
                        self.branch(
                            &at,
                            args,
                            answers,
                            options.map(|(i, raw)| (location(path, i + 1), raw)),
                        )
                    }
                    _ => match self.command(&at, cmd, args) {
                        Ok(op) => op,
                        Err(message) => {
                            self.program.error(
                                &at,
                                if message.starts_with("Unknown command") {
                                    "unknown_command"
                                } else {
                                    "command_syntax"
                                },
                                message,
                            );
                            Op::Unknown
                        }
                    },
                }
            } else if line.starts_with('>') {
                self.program.error(
                    &at,
                    "orphan_option",
                    "Option outside a contiguous @choice or @ask block",
                );
                Op::Unknown
            } else {
                let text = layout::with_names(line);
                self.glyphs(&at, &text);
                self.wrap_check(&at, &text, layout::TEXT_WIDTH, "paragraph");
                Op::Text { text }
            };
            self.emit(at, op);
        }
    }

    fn label(&mut self, at: Location, name: &str) {
        if !label_name(name) {
            self.program
                .error(&at, "invalid_label", format!("Invalid label {name:?}"));
            return;
        }
        if let Some(first) = self.labels.get(name) {
            self.program.error(
                &at,
                "duplicate_label",
                format!(
                    "Duplicate label {name} (first at {}:{})",
                    first.file, first.line
                ),
            );
        } else {
            self.labels.insert(name.into(), at.clone());
        }
        self.program.labels.push(Label {
            name: name.into(),
            at,
            instruction: self.program.instructions.len(),
        });
    }

    fn glyphs(&mut self, at: &Location, text: &str) {
        let bad: BTreeSet<_> = text.chars().filter(|&ch| !layout::known(ch)).collect();
        if !bad.is_empty() {
            let names = bad
                .iter()
                .map(|ch| format!("{ch} (U+{:04X})", *ch as u32))
                .collect::<Vec<_>>()
                .join(", ");
            self.program.error(
                at,
                "unsupported_glyph",
                format!("Characters outside the engine font: {names}"),
            );
        }
    }

    fn check_text(&mut self, at: &Location, text: &str, max: u16, what: &str) {
        self.glyphs(at, text);
        if layout::width(text, [4, 4]) > max {
            self.program.error(
                at,
                "layout_width",
                format!("{what} exceeds {max} pixels with the longest names"),
            );
        }
    }

    fn wrap_check(&mut self, at: &Location, text: &str, max: u16, what: &str) -> usize {
        match layout::layouts(text, max) {
            Ok(layouts) => {
                let most = layouts.iter().map(Vec::len).max().unwrap_or(0);
                if what == "choice" && most > 2 {
                    self.program.error(
                        at,
                        "choice_width",
                        format!("Choice needs {most} lines (maximum 2)"),
                    );
                }
                most
            }
            Err(message) => {
                self.program
                    .error(at, "layout_wrap", format!("{what}: {message}"));
                0
            }
        }
    }

    fn cond(&mut self, at: &Location, name: &str, invert: bool) -> Condition {
        let (flag, negated) = name
            .strip_prefix('!')
            .map_or((name, false), |flag| (flag, true));
        if !flag_name(flag) {
            self.program
                .error(at, "invalid_flag", format!("Invalid flag {name:?}"));
        }
        let global = self.globals.contains(flag) || self.program.endings.contains_key(flag);
        if !global && self.has_endings {
            self.locals.insert(flag.into());
        }
        Condition {
            flag: flag.into(),
            negated: negated != invert,
            global,
        }
    }

    fn resolve_partial_flag_scope(&mut self) {
        // Without the ending catalog, only explicit local writes identify local
        // flags. Treat other tests as potentially persistent across playthroughs.
        let resolve = |condition: &mut Condition| {
            condition.global |= !self.locals.contains(&condition.flag);
        };
        for instruction in &mut self.program.instructions {
            match &mut instruction.op {
                Op::Jump {
                    condition: Some(condition),
                    ..
                } => resolve(condition),
                Op::Choice { options, .. } => {
                    for condition in options.iter_mut().flat_map(|o| &mut o.conditions) {
                        resolve(condition);
                    }
                }
                _ => {}
            }
        }
    }

    fn branch(
        &mut self,
        at: &Location,
        args: &str,
        ask: bool,
        lines: impl Iterator<Item = (Location, impl AsRef<str>)>,
    ) -> Op {
        let question = if ask {
            let text = layout::with_names(args);
            if text.is_empty() {
                self.program
                    .error(at, "ask_question", "@ask needs a question");
            }
            self.check_text(at, &text, layout::TEXT_WIDTH, "question");
            text
        } else {
            if !matches!(args, "" | "inline") {
                self.program.error(
                    at,
                    "choice_syntax",
                    "@choice takes only the optional inline argument",
                );
            }
            String::new()
        };
        let mut options = Vec::new();
        let mut height = 0;
        let mut answers_seen = BTreeSet::new();
        let mut default_seen = false;
        for (location, raw) in lines {
            let raw = raw.as_ref();
            let fields = match fields(raw, !ask) {
                Ok(fields) => fields,
                Err(error) => {
                    self.program.error(&location, "malformed_option", error);
                    continue;
                }
            };
            let source_text = &raw[fields.text.clone()];
            let target = raw[fields.target].to_owned();
            let mut option = OptionLine {
                at: location,
                text: String::new(),
                source_text: source_text.into(),
                target,
                conditions: vec![],
                answers: vec![],
                default: false,
            };
            if ask {
                option.text = layout::normalize(source_text);
                option.default = option.text == "*";
                if option.default {
                    if default_seen {
                        self.program.error(
                            &option.at,
                            "duplicate_default",
                            "Only one default answer is allowed",
                        );
                    }
                    default_seen = true;
                } else {
                    for word in option.text.split_whitespace() {
                        if let Err(error) = Yonaki.validate_answer(word) {
                            self.program.error(
                                &option.at,
                                "answer_grid",
                                format!("{word:?}: {error}"),
                            );
                        }
                        if !answers_seen.insert(word.to_owned()) {
                            self.program.warn(
                                &option.at,
                                "duplicate_answer",
                                format!("{word:?} matches an earlier answer"),
                            );
                        }
                        option.answers.push(word.to_owned());
                    }
                }
            } else {
                option.text = layout::with_names(source_text);
                self.glyphs(&option.at, &option.text);
                height += self.wrap_check(&option.at, &option.text, layout::CHOICE_WIDTH, "choice");
                if fields.conditions.len() > 4 {
                    self.program.error(
                        &option.at,
                        "choice_condition_limit",
                        "At most four conditions per choice option",
                    );
                }
                option.conditions = fields
                    .conditions
                    .into_iter()
                    .map(|flag| self.cond(&option.at, flag, false))
                    .collect();
            }
            options.push(option);
        }
        if ask {
            if !default_seen || options.iter().all(|option| option.default) {
                self.program.error(
                    at,
                    "ask_branches",
                    "@ask needs a named answer and a default (> * -> label)",
                );
            }
            if options.iter().map(|o| o.answers.len()).sum::<usize>() > 255 {
                self.program
                    .error(at, "ask_limit", "At most 255 answer spellings");
            }
            Op::Ask { question, options }
        } else {
            if !(1..=8).contains(&options.len()) {
                self.program
                    .error(at, "choice_count", "@choice needs 1–8 options");
            }
            if height > 8 {
                self.program.error(
                    at,
                    "choice_height",
                    "The options need more than eight lines on an empty page",
                );
            }
            if !options.is_empty() && choice_can_fall_through(&options) {
                self.program.warn(
                    at,
                    "choice_all_gated",
                    "Every option is conditional. With none visible the script falls through",
                );
            }
            Op::Choice {
                inline: args == "inline",
                options,
            }
        }
    }

    fn asset(&mut self, at: &Location, kind: &str, name: &str) -> Option<String> {
        let key = (kind.into(), name.into());
        let is_ambience = kind == "se" && self.inventory.contains_key(&("amb".into(), name.into()));
        let found = self.inventory.get(&key);
        if found.is_none() && !is_ambience {
            let message = format!("No imported {kind} asset named {name}");
            if matches!(kind, "bg" | "sil") || self.audio_catalog {
                self.program.warn(at, "missing_asset", message);
            }
        }
        found.cloned().flatten()
    }

    fn command(&mut self, at: &Location, cmd: &str, args: &str) -> Result<Op> {
        let parts: Vec<_> = args.split_whitespace().collect();
        let op = match (cmd, parts.as_slice()) {
            ("chapter", [_, ..]) => {
                let title = layout::normalize(args);
                self.check_text(at, &title, layout::TEXT_WIDTH, "chapter title");
                self.chapters.insert(title.clone());
                Op::Chapter { title }
            }
            ("bg", [name]) => self.background(at, name, "fade", None),
            ("bg", [name, mode @ ("cut" | "fade" | "white" | "mosaic" | "keep")]) => {
                self.background(at, name, mode, None)
            }
            ("bg", [name, "fade", frames]) => {
                self.background(at, name, "fade", Some(number(frames, 1, 15)?))
            }
            ("sil", [name, slot] | [name, slot, _]) => {
                let color = parts.get(2).copied().unwrap_or("blue");
                let (tint, opacity) = match color {
                    "blue" => ([72, 90, 208], 58),
                    "white" => ([232, 236, 255], 45),
                    "red" => ([190, 24, 24], 60),
                    _ => return Err("Silhouette color must be blue, white or red".into()),
                };
                let (slot, x) = match *slot {
                    "l" => ("l".into(), 44),
                    "c" => ("c".into(), 100),
                    "r" => ("r".into(), 156),
                    s if s.starts_with("x=") => {
                        let tile = number(&s[2..], 0, 31)?;
                        (format!("x={tile}"), tile as u16 * 8)
                    }
                    _ => return Err("Silhouette position must be l, c, r or x=0..31".into()),
                };
                let path = self.asset(at, "sil", name);
                Op::Figure {
                    slot,
                    x,
                    name: (*name != "-").then(|| (*name).to_owned()),
                    color: color.into(),
                    tint,
                    opacity,
                    path,
                }
            }
            ("silclear", []) => Op::ClearFigures,
            (kind @ ("bgm" | "se" | "amb"), [name]) => {
                self.asset(at, kind, name);
                let channel = if kind == "se"
                    && self.inventory.contains_key(&("amb".into(), (*name).into()))
                    && !self.inventory.contains_key(&("se".into(), (*name).into()))
                {
                    "amb"
                } else {
                    kind
                };
                Op::Cue {
                    channel: channel.into(),
                    value: (*name).into(),
                    persistent: channel != "se",
                }
            }
            ("fx", [effect @ ("shake" | "flash" | "redflash" | "dark" | "light")]) => {
                effect_op(effect, None)
            }
            ("fx", [effect @ "ripple", arg @ ("on" | "off")]) => effect_op(effect, Some(arg)),
            (
                "fx",
                [
                    effect @ ("wait" | "out" | "play" | "glimpse" | "stain"),
                    arg,
                ],
            ) => {
                let max = match *effect {
                    "wait" => 65535,
                    _ => 15,
                };
                number(arg, 1, max)?;
                if *effect == "play" {
                    self.palette_plays.insert(self.program.instructions.len());
                }
                effect_op(effect, Some(arg))
            }
            (verb @ ("set" | "clr" | "setg" | "clrg"), [flag]) => {
                if !flag_name(flag) {
                    return Err(format!("Invalid flag {flag:?}"));
                }
                let global = verb.ends_with('g');
                let ending = self.program.endings.contains_key(*flag);
                if global && ending {
                    self.program
                        .error(at, "ending_flag", "Ending flags are set by @end");
                } else if global {
                    self.globals.insert((*flag).into());
                } else if ending || self.globals.contains(*flag) {
                    self.program
                        .error(at, "flag_scope", format!("{flag} is a global flag"));
                } else {
                    self.locals.insert((*flag).into());
                }
                Op::Flag {
                    flag: (*flag).into(),
                    global,
                    set: verb.starts_with("set"),
                }
            }
            (verb @ ("if" | "ifnot" | "ifg"), [flag, target]) => {
                let mut condition = self.cond(at, flag, verb == "ifnot");
                if verb == "ifg" && !condition.global {
                    if self.has_endings {
                        self.program.error(
                            at,
                            "flag_scope",
                            format!("{} is not a declared global flag", condition.flag),
                        );
                    }
                    condition.global = true;
                }
                Op::Jump {
                    target: (*target).into(),
                    condition: Some(condition),
                }
            }
            ("goto", [target]) => Op::Jump {
                target: (*target).into(),
                condition: None,
            },
            ("end", [id]) => {
                self.seen_end = true;
                if self.has_endings && !self.program.endings.contains_key(*id) {
                    self.program.error(
                        at,
                        "undefined_ending",
                        format!("Ending {id} is missing from endings.txt"),
                    );
                }
                Op::End { id: (*id).into() }
            }
            ("page", []) => Op::Page,
            ("title", []) => Op::Title,
            _ => {
                let known = [
                    "chapter", "bg", "sil", "silclear", "bgm", "se", "amb", "fx", "set", "clr",
                    "setg", "clrg", "if", "ifnot", "ifg", "goto", "end", "page", "title",
                ];
                return Err(if known.contains(&cmd) {
                    format!("Invalid arguments for @{cmd}")
                } else {
                    format!("Unknown command @{cmd} (preserved in source)")
                });
            }
        };
        Ok(op)
    }

    fn background(&mut self, at: &Location, name: &str, mode: &str, timing: Option<u32>) -> Op {
        let path = self.asset(at, "bg", name);
        Op::Background {
            name: name.into(),
            transition: mode.into(),
            timing,
            keep_text: mode == "keep",
            path,
            fill: (name == "white").then_some([255; 3]),
        }
    }

    fn check_palette_play(&mut self) {
        if self.palette_plays.is_empty() {
            return;
        }
        let mut labels = BTreeMap::new();
        for label in &self.program.labels {
            labels
                .entry(label.name.as_str())
                .or_insert(label.instruction);
        }
        let mut work: Vec<_> = self
            .program
            .entries
            .iter()
            .map(|entry| {
                (
                    labels[entry.as_str()],
                    "black",
                    self.program.readonly_entries.contains(entry),
                )
            })
            .collect();
        let instructions = &self.program.instructions;
        // Only the ability to animate matters until another @bg sets the
        // picture. Track each animation state separately for each entry mode.
        let mut seen = vec![[[false; 2]; 2]; instructions.len()];
        let mut errors = BTreeMap::new();
        while let Some((index, mut background, readonly)) = work.pop() {
            let Some(instruction) = instructions.get(index) else {
                continue;
            };
            let animated = ANIMATED_BG.contains(&background);
            if std::mem::replace(
                &mut seen[index][usize::from(readonly)][usize::from(animated)],
                true,
            ) {
                continue;
            }
            if !animated && self.palette_plays.contains(&index) {
                errors.insert(index, (instruction.at.clone(), format!(
                    "@fx play can run on {background}, which has no animation. Animated backgrounds are {}.",
                    ANIMATED_BG.join(", ")
                )));
            }
            match &instruction.op {
                Op::Background { name, .. } => background = name,
                Op::Jump { target, condition } => {
                    if let Some(&target) = labels.get(target.as_str()) {
                        work.push((target, background, readonly));
                    }
                    if condition.is_none() {
                        continue;
                    }
                }
                Op::Ask { .. } if readonly => continue,
                Op::Choice { options, .. } | Op::Ask { options, .. } => {
                    work.extend(options.iter().filter_map(|option| {
                        labels
                            .get(option.target.as_str())
                            .map(|&target| (target, background, readonly))
                    }));
                    if matches!(&instruction.op, Op::Ask { .. })
                        || !choice_can_fall_through(options)
                    {
                        continue;
                    }
                }
                Op::End { .. } | Op::Title => continue,
                _ => {}
            }
            work.push((index + 1, background, readonly));
        }
        for (_, (at, message)) in errors {
            self.program.error(&at, "background_no_animation", message);
        }
    }
}

fn head(s: &str) -> (&str, &str) {
    s.split_once(char::is_whitespace)
        .map_or((s, ""), |(head, rest)| (head, rest.trim_start()))
}

fn label_name(s: &str) -> bool {
    !s.is_empty() && s.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')
}

fn flag_name(s: &str) -> bool {
    label_name(s) && !s.as_bytes()[0].is_ascii_digit()
}

fn number(n: &str, min: u32, max: u32) -> Result<u32> {
    n.bytes()
        .all(|b| b.is_ascii_digit())
        .then(|| n.parse::<u32>().ok())
        .flatten()
        .filter(|value| (min..=max).contains(value))
        .ok_or_else(|| format!("Expected a number in {min}..={max}"))
}

fn effect_op(effect: &str, argument: Option<&str>) -> Op {
    let change = match effect {
        "dark" => Some(EffectChange::Darken(true)),
        "light" => Some(EffectChange::Darken(false)),
        "out" => Some(EffectChange::BlankDisplay),
        _ => None,
    };
    let cue = argument.map_or_else(|| effect.to_owned(), |arg| format!("{effect} {arg}"));
    Op::Effect { cue, change }
}

struct Fields<'a> {
    conditions: Vec<&'a str>,
    text: Range<usize>,
    target: Range<usize>,
}

fn fields(raw: &str, choice: bool) -> Result<Fields<'_>> {
    let mut left = raw
        .trim_start()
        .strip_prefix('>')
        .ok_or("Expected an option line")?
        .trim_start();
    let (body, target) = left.rsplit_once("->").ok_or("Expected > text -> label")?;
    let target = target.trim();
    if !label_name(target) {
        return Err("The option target must be a label".into());
    }
    left = body.trim_end();
    let mut conditions = Vec::new();
    if choice {
        while let Some(rest) = left.strip_prefix('{') {
            let (flag, rest) = rest
                .split_once('}')
                .ok_or("Expected a closing } for the option condition")?;
            conditions.push(flag.trim());
            left = rest.trim_start();
        }
    }
    if left.is_empty() {
        return Err("The option text is empty".into());
    }
    let range = |part: &str| {
        let start = part.as_ptr() as usize - raw.as_ptr() as usize;
        start..start + part.len()
    };
    Ok(Fields {
        conditions,
        text: range(left),
        target: range(target),
    })
}

pub fn option_line(raw: &str, mode: OptionMode, text: &str, target: &str) -> Result<String> {
    let choice = matches!(mode, OptionMode::Choice);
    let fields = fields(raw, choice)?;
    let text = text.trim();
    if text.is_empty() || text.contains(['\n', '\r']) || !label_name(target) {
        return Err("Enter single-line option text and a valid target label".into());
    }
    if choice {
        let normalized = layout::with_names(text);
        if text.starts_with('{')
            || !normalized.chars().all(layout::known)
            || layout::layouts(&normalized, layout::CHOICE_WIDTH)?
                .iter()
                .any(|lines| lines.len() > 2)
        {
            return Err("Choice text must fit two lines and use supported glyphs".into());
        }
    } else {
        if (text == "*") != (&raw[fields.text.clone()] == "*") {
            return Err("Use the source editor to change which answer is the default".into());
        }
        if text != "*" {
            for word in layout::normalize(text).split_whitespace() {
                Yonaki.validate_answer(word)?;
            }
        }
    }
    Ok(format!(
        "{}{text}{}{target}{}",
        &raw[..fields.text.start],
        &raw[fields.text.end..fields.target.start],
        &raw[fields.target.end..]
    ))
}
