mod layout;
mod parse;

use novel_core::{Command, Format, Layout, OptionMode, Program, Project, Result, image_type};

pub struct Yonaki;

impl Yonaki {
    pub fn endings_path<'a>(project: &'a Project, script: &str) -> Result<Option<&'a str>> {
        parse::endings_path(project, Some(script))
    }

    pub fn is_text_path(path: &str) -> bool {
        let name = path.rsplit('/').next().unwrap_or(path);
        name.ends_with(".txt") || name == "novel-assets.json"
    }

    pub fn is_artwork_path(path: &str) -> bool {
        asset_kind(path).is_some()
    }

    pub fn attachment_path(name: &str, active_script: &str) -> String {
        if is_script_name(name)
            && let Some((directory, _)) = active_script.rsplit_once('/')
        {
            return format!("{directory}/{name}");
        }
        name.to_owned()
    }
}

impl Format for Yonaki {
    fn name(&self) -> &'static str {
        "Yonaki scenario"
    }
    fn layout(&self) -> Layout {
        layout::layout()
    }
    fn commands(&self) -> Vec<Command> {
        commands()
    }
    fn accept_path(&self, path: &str) -> bool {
        if path.split('/').any(|part| part.starts_with('.')) {
            return false;
        }
        Self::is_text_path(path) || Self::is_artwork_path(path)
    }
    fn new_source(&self) -> (&'static str, &'static str) {
        ("scenario/01.txt", "*start\n@title\n")
    }
    fn parse(&self, project: &Project) -> Program {
        parse::parse(project)
    }
    fn wrap(&self, text: &str, width: u16, names: &[String]) -> Result<Vec<String>> {
        layout::wrap(text, width, names)
    }
    fn width(&self, text: &str, names: &[String]) -> u16 {
        layout::display_width(text, names)
    }
    fn substitute(&self, text: &str, names: &[String]) -> String {
        layout::substitute(text, names)
    }
    fn normalize_answer(&self, answer: &str) -> String {
        layout::normalize(answer)
    }
    fn validate_answer(&self, answer: &str) -> Result<()> {
        if !(1..=layout::NAME_MAX).contains(&answer.chars().count())
            || !answer.chars().all(layout::on_grid)
        {
            return Err("Use 1–4 characters from the kana or kanji name grid".into());
        }
        Ok(())
    }
    fn option_line(
        &self,
        original: &str,
        mode: OptionMode,
        text: &str,
        target: &str,
    ) -> Result<String> {
        parse::option_line(original, mode, text, target)
    }
}

fn is_script_name(name: &str) -> bool {
    name.ends_with(".txt") && name != "endings.txt"
}

fn asset_kind(path: &str) -> Option<&str> {
    let (parent, _) = path.rsplit_once('/')?;
    let kind = parent.rsplit('/').next()?;
    (matches!(kind, "bg" | "sil") && image_type(path).is_some()).then_some(kind)
}

fn commands() -> Vec<Command> {
    [
        ("chapter", "@chapter title", "@chapter 章", None),
        ("label", "*label", "*label", None),
        (
            "bg",
            "@bg name [cut|fade [1–15]|white|mosaic|keep]",
            "@bg black cut",
            Some("bg"),
        ),
        (
            "sil",
            "@sil name l|c|r|x=0..31 [blue|white|red]",
            "@sil - c",
            Some("sil"),
        ),
        ("silclear", "@silclear", "@silclear", None),
        ("bgm", "@bgm name|stop|fade", "@bgm stop", Some("bgm")),
        ("se", "@se name", "@se name", Some("se")),
        ("amb", "@amb name|off", "@amb off", Some("amb")),
        (
            "fx",
            "@fx shake|flash|redflash|dark|light|ripple on/off|wait N|out N|play N|glimpse N|stain N",
            "@fx wait 60",
            None,
        ),
        (
            "choice",
            "@choice [inline]",
            "@choice\n> 選択肢 -> start",
            None,
        ),
        (
            "ask",
            "@ask question",
            "@ask その名は？\n> 航 -> start\n> * -> start",
            None,
        ),
        ("goto", "@goto label", "@goto start", None),
        ("if", "@if|@ifnot|@ifg flag label", "@if flag start", None),
        ("set", "@set|@clr|@setg|@clrg flag", "@set flag", None),
        ("page", "@page", "@page", None),
        ("end", "@end ID", "@end E01", None),
        ("title", "@title", "@title", None),
    ]
    .into_iter()
    .map(|(name, syntax, template, asset_kind)| Command {
        name,
        syntax,
        template,
        asset_kind,
    })
    .collect()
}
