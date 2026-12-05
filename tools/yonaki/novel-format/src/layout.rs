use novel_core::{Layout, Result};
use serde::Deserialize;
use std::{collections::BTreeSet, sync::LazyLock};

pub const NAME_MAX: usize = 4;
/// px of a full-width glyph (tools/yonaki/font.py WIDTH); ASCII is half.
const GLYPH: u16 = 12;
/// A story line and an option line (tools/yonaki/script.py LINE_PX, CHOICE_PX).
pub const TEXT_WIDTH: u16 = 228;
pub const CHOICE_WIDTH: u16 = 192;
const NAMES: [(&str, char); 2] = [("航", '\u{3}'), ("千尋", '\u{4}')];
pub const NO_START: &str = "、。，．・：；？！ー…‥」』）］｝〕〉》】ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ々〜゛゜ヽヾゝゞ,.:;?!)]}";
pub const NO_END: &str = "「『（［｛〔〈《【([{";
const NO_SPLIT: &str = "…‥―";

#[derive(Deserialize)]
struct CharacterSource {
    glyphs: String,
    grid: String,
}

static CHARACTERS: LazyLock<(BTreeSet<char>, BTreeSet<char>)> = LazyLock::new(|| {
    let source: CharacterSource = serde_json::from_str(include_str!("../characters.json"))
        .expect("generated Yonaki character metadata");
    (
        source.glyphs.chars().collect(),
        source.grid.chars().collect(),
    )
});

pub fn known(ch: char) -> bool {
    CHARACTERS.0.contains(&ch) || NAMES.iter().any(|&(_, code)| ch == code)
}

pub fn on_grid(ch: char) -> bool {
    CHARACTERS.1.contains(&ch)
}

pub fn layout() -> Layout {
    Layout {
        screen_width: 256,
        screen_height: 224,
        // the 192-row photo stretched over the screen (src/yonaki/pic.inc StretchTables)
        picture_y: 0,
        picture_height: 224,
        text_x: 12,
        text_y: 24,
        choice_x: 40,
        choice_letter_x: 24,
        text_width: TEXT_WIDTH,
        choice_width: CHOICE_WIDTH,
        glyph_size: GLYPH,
        line_height: 23,
        gap_height: 8,
        page_lines: 8,
        // src/yonaki/yonaki.s OPT_PX, OPT_PHASE, OPT_END
        choice_line_height: 24,
        choice_phase: 0,
        choice_height: 194,
        name_max: NAME_MAX,
        figure_height: 187,
        figure_width: 56,
        default_names: NAMES.iter().map(|(name, _)| (*name).to_owned()).collect(),
        initial_background: "black",
    }
}

pub fn normalize(s: &str) -> String {
    let mut out = String::new();
    let mut previous = None;
    let mut non_ascii = false;
    let mut chars = s.chars().peekable();
    while let Some(ch) = chars.next() {
        let normalized =
            match ch {
                '!' | '?' if non_ascii || chars.peek().is_some_and(|c| !c.is_ascii()) => {
                    if ch == '!' { '！' } else { '？' }
                }
                ' ' if matches!(previous, Some('！' | '？')) => '　',
                '—' | '–' => '―',
                '～' | '〰' => '〜',
                '－' => '−',
                '･' => '・',
                _ => ch,
            };
        non_ascii |= !ch.is_ascii();
        out.push(normalized);
        previous = Some(normalized);
    }
    out
}

pub fn with_names(s: &str) -> String {
    NAMES.iter().fold(normalize(s), |text, (name, code)| {
        text.replace(name, &code.to_string())
    })
}

pub fn substitute(s: &str, names: &[String]) -> String {
    // Replace tokens once so a replacement that itself contains a default
    // reading cannot cause another substitution.
    let mut out = String::new();
    for ch in s.chars() {
        if let Some(index) = NAMES.iter().position(|&(_, code)| ch == code) {
            out.push_str(&names[index]);
        } else {
            out.push(ch);
        }
    }
    out
}

fn glyph_width(ch: char, lens: [u16; 2]) -> u16 {
    match ch {
        '\u{3}' => lens[0] * GLYPH,
        '\u{4}' => lens[1] * GLYPH,
        ch if ch.is_ascii() => GLYPH / 2,
        _ => GLYPH,
    }
}

fn name_lengths(names: &[String]) -> [u16; 2] {
    [
        names[0].chars().count() as u16,
        names[1].chars().count() as u16,
    ]
}

pub fn width(text: &str, lens: [u16; 2]) -> u16 {
    text.chars()
        .map(|c| glyph_width(c, lens))
        .fold(0, u16::saturating_add)
}

pub fn display_width(text: &str, names: &[String]) -> u16 {
    width(text, name_lengths(names))
}

pub fn wrap(text: &str, max: u16, names: &[String]) -> Result<Vec<String>> {
    wrap_lengths(text, max, name_lengths(names))
}

fn breakable(a: char, b: char) -> bool {
    !(NO_START.contains(b)
        || NO_END.contains(a)
        || (NO_SPLIT.contains(a) && NO_SPLIT.contains(b))
        || (a.is_ascii_alphanumeric() && b.is_ascii_alphanumeric()))
}

fn wrap_lengths(text: &str, max: u16, lens: [u16; 2]) -> Result<Vec<String>> {
    let mut lines = Vec::new();
    let mut current = Vec::new();
    let mut used = 0;
    for ch in text.chars() {
        let step = glyph_width(ch, lens);
        current.push(ch);
        if used + step > max {
            let Some(cut) = (1..current.len())
                .rev()
                .find(|&i| breakable(current[i - 1], current[i]))
            else {
                return Err("Line cannot wrap within the pixel limit".into());
            };
            let rest = current.split_off(cut);
            lines.push(current.iter().collect());
            current = rest;
            used = current.iter().map(|&c| glyph_width(c, lens)).sum();
            if used > max {
                return Err("Line cannot wrap within the pixel limit".into());
            }
        } else {
            used += step;
        }
    }
    if !current.is_empty() {
        lines.push(current.iter().collect());
    }
    Ok(lines)
}

pub fn layouts(text: &str, max: u16) -> Result<Vec<Vec<String>>> {
    if text.contains(['\u{3}', '\u{4}']) {
        (1..=NAME_MAX as u16)
            .flat_map(|a| (1..=NAME_MAX as u16).map(move |b| [a, b]))
            .map(|lens| wrap_lengths(text, max, lens))
            .collect()
    } else {
        Ok(vec![wrap_lengths(text, max, [1, 2])?])
    }
}
