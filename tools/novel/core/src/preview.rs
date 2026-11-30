use crate::{
    Condition, EffectChange, Format, Layout, Location, Op, OptionLine, Program, Project, Result,
};
use base64::{Engine, engine::general_purpose::STANDARD};
use serde::{Deserialize, Serialize};
use std::{
    collections::{BTreeMap, BTreeSet, VecDeque},
    fmt::Write as _,
};

#[derive(Default, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct PreviewConfig {
    pub entry: Option<String>,
    pub names: Vec<String>,
    pub globals: BTreeSet<String>,
}

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case", deny_unknown_fields)]
pub enum Action {
    Next,
    Select { index: usize },
    Answer { text: String },
}

#[derive(Clone, Serialize)]
pub struct Row {
    pub x: u16,
    pub y: u16,
    pub width: u16,
    pub text: String,
}

#[derive(Clone, Serialize)]
pub struct Figure {
    pub x: u16,
    pub color: String,
    pub tint: [u8; 3],
    pub opacity: u8,
    pub name: String,
    pub path: Option<String>,
}

#[derive(Serialize)]
pub struct Decision {
    pub index: usize,
    pub text: String,
    pub target: String,
    pub at: Location,
}

#[derive(Serialize)]
pub struct Frame {
    pub at: Option<Location>,
    pub rows: Vec<Row>,
    pub options: Vec<Decision>,
    pub question: Option<String>,
    pub terminal: Option<String>,
    pub background: String,
    pub background_path: Option<String>,
    pub background_fill: Option<[u8; 3]>,
    pub blanked: bool,
    pub transition: Option<String>,
    pub figures: Vec<Figure>,
    pub dark: bool,
    pub rain: bool,
    pub cues: Vec<String>,
    pub tracks: BTreeMap<String, String>,
    pub chapter: Option<String>,
}

pub struct Preview {
    frame: Frame,
    ip: usize,
    names: Vec<String>,
    readonly: bool,
    locals: BTreeSet<String>,
    globals: BTreeSet<String>,
    height: u16,
    last_text: Vec<String>,
    chunks: VecDeque<Vec<String>>,
    figures: BTreeMap<String, Figure>,
    pending: Pending,
}

enum Pending {
    Next,
    Choice {
        inline: bool,
        options: Vec<OptionLine>,
    },
    Ask(Vec<OptionLine>),
    Finished,
}

impl Preview {
    pub fn new(format: &dyn Format, program: &Program, config: PreviewConfig) -> Result<Self> {
        let layout = format.layout();
        let names = if config.names.is_empty() {
            layout.default_names
        } else {
            config.names
        };
        if names.len() != format.layout().default_names.len() {
            return Err("Supply a name for every name field".into());
        }
        for name in &names {
            format.validate_answer(name)?;
        }
        let label = match config
            .entry
            .as_deref()
            .or_else(|| program.entries.first().map(String::as_str))
        {
            Some(entry) => Some(
                program
                    .label(entry)
                    .ok_or_else(|| format!("Undefined entry {entry:?}"))?,
            ),
            None => None,
        };
        let readonly = label.is_some_and(|label| program.readonly_entries.contains(&label.name));
        let mut preview = Self {
            frame: Frame {
                at: None,
                rows: vec![],
                options: vec![],
                question: None,
                terminal: None,
                background: layout.initial_background.into(),
                background_path: None,
                background_fill: None,
                blanked: false,
                transition: None,
                figures: vec![],
                dark: false,
                rain: false,
                cues: vec![],
                tracks: BTreeMap::new(),
                chapter: None,
            },
            ip: label.map_or(0, |label| label.instruction),
            names,
            readonly,
            locals: BTreeSet::new(),
            globals: config.globals,
            height: 0,
            last_text: vec![],
            chunks: VecDeque::new(),
            figures: BTreeMap::new(),
            pending: Pending::Next,
        };
        preview.advance(format, program);
        Ok(preview)
    }

    pub fn frame(&self) -> &Frame {
        &self.frame
    }

    pub fn step(&mut self, format: &dyn Format, program: &Program, action: Action) -> Result<()> {
        let mut echo = None;
        let mut jump = None;
        let mut clear = false;
        match (&self.pending, action) {
            (Pending::Next, Action::Next) => {}
            (Pending::Choice { inline, options }, Action::Select { index }) => {
                let option = options.get(index).ok_or("Choice index is out of range")?;
                jump = Some(target(program, &option.target)?);
                if *inline {
                    echo = Some(option.text.clone());
                } else {
                    clear = true;
                }
            }
            (Pending::Ask(options), Action::Answer { text }) => {
                let text = format.normalize_answer(text.trim());
                format.validate_answer(&text)?;
                let option = options
                    .iter()
                    .find(|option| option.answers.contains(&text))
                    .or_else(|| options.iter().rfind(|option| option.default))
                    .ok_or("Missing default answer")?;
                jump = Some(target(program, &option.target)?);
                clear = true;
            }
            (Pending::Finished, _) => return Err("Preview has ended".into()),
            _ => return Err("This preview frame expects a different action".into()),
        }
        self.pending = Pending::Next;
        self.frame.cues.clear();
        self.frame.transition = None;
        self.frame.options.clear();
        self.frame.question = None;
        if clear {
            self.clear();
        } else {
            self.frame
                .rows
                .retain(|row| row.y < format.layout().text_y + self.height);
        }
        if let Some(ip) = jump {
            self.ip = ip;
        }
        if let Some(text) = echo {
            let layout = format.layout();
            let lines = self.lines(format, &text, layout.text_width);
            self.pages(&layout, lines);
            if let Some(lines) = self.chunks.pop_front() {
                self.draw(format, &layout, lines);
                if self.chunks.is_empty() {
                    // The engine draws the inline echo without waiting. Expose its
                    // frame so an author can inspect it before the next command.
                    return Ok(());
                }
            }
        }
        self.advance(format, program);
        Ok(())
    }

    fn test(&self, condition: &Condition) -> bool {
        let flags = if condition.global {
            &self.globals
        } else {
            &self.locals
        };
        flags.contains(&condition.flag) != condition.negated
    }

    fn clear(&mut self) {
        self.height = 0;
        self.frame.rows.clear();
        self.last_text.clear();
    }

    fn lines(&self, format: &dyn Format, text: &str, width: u16) -> Vec<String> {
        format
            .wrap(text, width, &self.names)
            .unwrap_or_else(|_| vec![text.into()])
    }

    fn pages(&mut self, layout: &Layout, lines: Vec<String>) {
        self.chunks = lines
            .chunks(layout.page_lines)
            .map(<[String]>::to_vec)
            .collect();
    }

    fn row(&mut self, format: &dyn Format, layout: &Layout, x: u16, text: &str) {
        self.frame.rows.push(Row {
            x,
            y: layout.text_y + self.height,
            width: format.width(text, &self.names),
            text: format.substitute(text, &self.names),
        });
    }

    fn draw(&mut self, format: &dyn Format, layout: &Layout, lines: Vec<String>) {
        self.frame.blanked = false;
        if self.height + (lines.len() as u16) * layout.line_height
            > (layout.page_lines as u16) * layout.line_height
        {
            self.clear();
        }
        for line in &lines {
            self.row(format, layout, layout.text_x, line);
            self.height += layout.line_height;
        }
        self.last_text = lines;
    }

    fn decision(
        &mut self,
        format: &dyn Format,
        layout: &Layout,
        inline: bool,
        mut options: Vec<OptionLine>,
    ) {
        self.frame.blanked = false;
        let lines: Vec<_> = options
            .iter()
            .map(|option| self.lines(format, &option.text, layout.choice_width))
            .collect();
        let total =
            (lines.iter().map(Vec::len).sum::<usize>() as u16).saturating_mul(layout.line_height);
        let needed = total.saturating_add(layout.gap_height);
        if self.height > 0 && self.height.saturating_add(needed) > layout.choice_height {
            let last = std::mem::take(&mut self.last_text);
            self.clear();
            if inline
                && (last.len() as u16 * layout.line_height).saturating_add(needed)
                    <= layout.choice_height
            {
                self.draw(format, layout, last);
            }
        }
        let previous = self.height;
        if previous > 0 {
            self.height += layout.gap_height;
        }
        for (index, lines) in lines.into_iter().enumerate() {
            if let Some(letter) = char::from_u32('Ａ' as u32 + index as u32) {
                self.row(format, layout, layout.choice_letter_x, &letter.to_string());
            }
            for line in lines {
                if self.height < layout.choice_height {
                    self.row(format, layout, layout.choice_x, &line);
                    self.height += layout.line_height;
                }
            }
        }
        self.height = previous;

        // Opening and demo playback confirm the first visible option.
        if self.readonly {
            options.truncate(1);
        }
        self.frame
            .options
            .extend(options.iter().enumerate().map(|(index, option)| Decision {
                index,
                text: format.substitute(&option.text, &self.names),
                target: option.target.clone(),
                at: option.at.clone(),
            }));
        self.pending = Pending::Choice { inline, options };
    }

    fn finish(&mut self, message: String) {
        self.frame.terminal = Some(message);
        self.pending = Pending::Finished;
    }

    fn advance(&mut self, format: &dyn Format, program: &Program) {
        let layout = format.layout();
        if let Some(lines) = self.chunks.pop_front() {
            self.draw(format, &layout, lines);
            return;
        }
        let mut visited = BTreeSet::new();
        while let Some(instruction) = program.instructions.get(self.ip) {
            // Include flags to allow loops that change state before leaving. Bound
            // the run for malformed or extraordinarily long non-yielding paths.
            if visited.len() >= 4096
                || !visited.insert((self.ip, self.locals.clone(), self.globals.clone()))
            {
                self.finish("Preview stopped in a loop without an interactive frame".into());
                return;
            }
            self.frame.at = Some(instruction.at.clone());
            self.ip += 1;
            match &instruction.op {
                Op::Text { text } => {
                    let lines = self.lines(format, text, layout.text_width);
                    self.pages(&layout, lines);
                    if let Some(lines) = self.chunks.pop_front() {
                        self.draw(format, &layout, lines);
                        return;
                    }
                }
                Op::Gap
                    if self.height > 0
                        && self.height < layout.page_lines as u16 * layout.line_height =>
                {
                    self.height += layout.gap_height;
                }
                Op::Gap => {}
                Op::Page => self.clear(),
                Op::Chapter { title } => self.frame.chapter = Some(title.clone()),
                Op::Jump {
                    target: name,
                    condition,
                } => {
                    if condition.as_ref().is_none_or(|cond| self.test(cond)) {
                        match target(program, name) {
                            Ok(ip) => self.ip = ip,
                            Err(error) => {
                                self.finish(error);
                                return;
                            }
                        }
                    }
                }
                Op::Flag { flag, global, set } => {
                    if *global && self.readonly {
                        continue;
                    }
                    let flags = if *global {
                        &mut self.globals
                    } else {
                        &mut self.locals
                    };
                    if *set {
                        flags.insert(flag.clone());
                    } else {
                        flags.remove(flag);
                    }
                }
                Op::Choice { inline, options } => {
                    let visible: Vec<_> = options
                        .iter()
                        .filter(|o| o.conditions.iter().all(|c| self.test(c)))
                        .cloned()
                        .collect();
                    if !visible.is_empty() {
                        self.decision(format, &layout, *inline, visible);
                        return;
                    }
                }
                Op::Ask { .. } | Op::End { .. } if self.readonly => {
                    self.finish("Return to title".into());
                    return;
                }
                Op::Ask { question, options } => {
                    self.frame.blanked = false;
                    self.clear();
                    self.row(format, &layout, layout.text_x, question);
                    self.frame.question = Some(self.frame.rows[0].text.clone());
                    self.pending = Pending::Ask(options.clone());
                    return;
                }
                Op::Background {
                    name,
                    transition,
                    timing,
                    keep_text,
                    path,
                    fill,
                } => {
                    if !keep_text && !self.frame.rain {
                        self.clear();
                    }
                    self.frame.dark = false;
                    self.figures.clear();
                    self.frame.figures.clear();
                    while let Some(next) = program.instructions.get(self.ip) {
                        if !self.place_figure(&next.op) {
                            break;
                        }
                        self.ip += 1;
                    }
                    self.frame.background = name.clone();
                    self.frame.background_path = path.clone();
                    self.frame.background_fill = *fill;
                    self.frame.blanked = false;
                    self.frame.transition = Some(timing.map_or_else(
                        || transition.clone(),
                        |frames| format!("{transition} · {frames} frames/step"),
                    ));
                    return;
                }
                Op::Figure { .. } | Op::ClearFigures => {
                    self.place_figure(&instruction.op);
                }
                Op::Cue {
                    channel,
                    value,
                    persistent,
                } => {
                    self.frame.cues.push(format!("{channel}: {value}"));
                    if *persistent {
                        self.frame.tracks.insert(channel.clone(), value.clone());
                    }
                }
                Op::Effect { cue, change } => {
                    self.frame.cues.push(cue.clone());
                    match change {
                        Some(EffectChange::Darken(dark)) => self.frame.dark = *dark,
                        Some(EffectChange::Rain(rain)) => {
                            self.frame.rain = *rain;
                            if !rain {
                                self.clear();
                            }
                        }
                        Some(EffectChange::BlankDisplay) => self.frame.blanked = true,
                        None => {}
                    }
                    return;
                }
                Op::End { id } => {
                    let ending = program.endings.get(id);
                    self.globals.insert(id.clone());
                    if let Some(ending) = ending {
                        self.globals.extend(ending.flags.iter().cloned());
                    }
                    self.finish(ending.map_or_else(
                        || format!("Ending {id}"),
                        |e| format!("Ending {id} · {}", e.title),
                    ));
                    return;
                }
                Op::Title => {
                    self.finish("Return to title".into());
                    return;
                }
                Op::Unknown => {
                    self.finish(
                        "Preview stopped at an unsupported or malformed instruction".into(),
                    );
                    return;
                }
            }
        }
        self.finish("End of script".into());
    }

    fn place_figure(&mut self, op: &Op) -> bool {
        match op {
            Op::Figure {
                slot,
                x,
                name,
                color,
                tint,
                opacity,
                path,
            } => {
                if let Some(name) = name {
                    self.figures.insert(
                        slot.clone(),
                        Figure {
                            x: *x,
                            color: color.clone(),
                            tint: studio_core::rgb(studio_core::bgr555(*tint)),
                            opacity: *opacity,
                            name: name.clone(),
                            path: path.clone(),
                        },
                    );
                } else {
                    self.figures.remove(slot);
                }
            }
            Op::ClearFigures => self.figures.clear(),
            _ => return false,
        }
        self.frame.figures = self.figures.values().cloned().collect();
        true
    }
}

fn target(program: &Program, name: &str) -> Result<usize> {
    program
        .label(name)
        .map(|label| label.instruction)
        .ok_or_else(|| format!("Undefined target {name:?}"))
}

fn xml(value: &str) -> String {
    value
        .chars()
        .filter(|ch| matches!(ch, '\t' | '\n' | '\r' | '\u{20}'..='\u{d7ff}' | '\u{e000}'..='\u{fffd}' | '\u{10000}'..='\u{10ffff}'))
        .collect::<String>()
        .replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
}

pub fn image_type(path: &str) -> Option<&'static str> {
    match path.rsplit('.').next()?.to_ascii_lowercase().as_str() {
        "png" => Some("image/png"),
        "jpg" | "jpeg" => Some("image/jpeg"),
        "webp" => Some("image/webp"),
        _ => None,
    }
}

pub fn render_svg(layout: &Layout, frame: &Frame, project: &Project) -> String {
    let (w, h) = (layout.screen_width, layout.screen_height);
    let backdrop = if frame.blanked { "black" } else { "#090a0d" };
    let mut svg = format!(
        r##"<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">
<title>Approximate scenario preview</title>
<style>.novel-row{{fill:white;stroke:#191919;stroke-width:2;paint-order:stroke;font:12px monospace}}</style>
<rect width="{w}" height="{h}" fill="{backdrop}"/>
"##
    );
    if frame.blanked {
        svg.push_str("</svg>\n");
        return svg;
    }
    let picture_y = layout.picture_y;
    let picture_height = layout.picture_height;
    if let Some([r, g, b]) = frame.background_fill {
        let _ = writeln!(
            svg,
            r##"<rect y="{picture_y}" width="{w}" height="{picture_height}" fill="#{r:02x}{g:02x}{b:02x}"/>"##
        );
    }
    let asset_url = |path: &str| {
        let mime = image_type(path)?;
        let bytes = project.bytes(path)?;
        Some(format!("data:{mime};base64,{}", STANDARD.encode(bytes)))
    };
    if let Some(url) = frame.background_path.as_deref().and_then(asset_url) {
        let _ = writeln!(
            svg,
            r#"<image x="0" y="{picture_y}" width="{w}" height="{picture_height}" preserveAspectRatio="xMidYMid slice" href="{url}"/>"#
        );
    }
    for (index, figure) in frame.figures.iter().enumerate() {
        if let Some(url) = figure.path.as_deref().and_then(asset_url) {
            let y = picture_y + picture_height - layout.figure_height;
            let height = layout.figure_height;
            let width = layout.figure_width;
            let x = figure.x;
            let [r, g, b] = figure.tint;
            let opacity = f32::from(figure.opacity) / 100.0;
            // Original silhouette images can have a white matte. Use inverse
            // luminance and retain any source transparency for the preview.
            let _ = writeln!(
                svg,
                r##"<filter id="novel-figure-{index}" color-interpolation-filters="sRGB">
<feColorMatrix values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  -.2126 -.7152 -.0722 0 1" result="mask"/>
<feComposite in="mask" in2="SourceAlpha" operator="in" result="shape"/>
<feFlood flood-color="#{r:02x}{g:02x}{b:02x}" result="tint"/>
<feComposite in="tint" in2="shape" operator="in"/>
</filter>
<image x="{x}" y="{y}" width="{width}" height="{height}" preserveAspectRatio="xMidYMax meet" filter="url(#novel-figure-{index})" opacity="{opacity}" href="{url}"/>"##
            );
        }
    }
    if frame.rain {
        let _ = writeln!(
            svg,
            r##"<pattern id="novel-rain" width="19" height="31" patternUnits="userSpaceOnUse"><path d="M1 11l4 -8M9 30l6 -12" stroke="#9eafd8" opacity=".44"/></pattern>
<rect y="{picture_y}" width="{w}" height="{picture_height}" fill="url(#novel-rain)"/>"##
        );
    }
    if frame.dark || frame.question.is_some() {
        let _ = writeln!(
            svg,
            r#"<rect y="{picture_y}" width="{w}" height="{picture_height}" fill="black" opacity=".5"/>"#
        );
    }
    for row in &frame.rows {
        let (x, y, width, text) = (row.x, row.y + 11, row.width, xml(&row.text));
        if width > 0 {
            let _ = writeln!(
                svg,
                r#"<text class="novel-row" x="{x}" y="{y}" textLength="{width}" lengthAdjust="spacingAndGlyphs" xml:space="preserve">{text}</text>"#
            );
        }
    }
    if let Some(text) = &frame.terminal {
        let (x, y) = (w / 2, h / 2 - 7);
        let _ = writeln!(
            svg,
            r#"<text class="novel-row" x="{x}" y="{y}" text-anchor="middle">{}</text>"#,
            xml(text)
        );
    }
    svg.push_str("</svg>\n");
    svg
}
