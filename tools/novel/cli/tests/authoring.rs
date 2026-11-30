use novel_core::{
    Action, Edit, Format, Location, Preview, PreviewConfig, Project, Severity, analyze, apply_edit,
    render_svg, update_text,
};
use std::process::Command;
use yonaki_novel_format::Yonaki;

const SOURCE: &str = include_str!("../../tests/fixture/scenario/01.txt");
const FINISH: &str = include_str!("../../tests/fixture/scenario/02.txt");
const ENDINGS: &str = include_str!("../../tests/fixture/endings.txt");

fn project(src: &str) -> Project {
    let mut project = Project::default();
    for (file, text) in [
        ("scenario/01.txt", src),
        ("scenario/02.txt", FINISH),
        ("endings.txt", ENDINGS),
    ] {
        project
            .insert(file.into(), text.as_bytes().to_vec())
            .unwrap();
    }
    project
}

#[test]
fn round_trip_and_minimal_edits() {
    let source = SOURCE.replace(
        "> {seen} 近づく -> question",
        "  >  {seen}  近づく  ->  question   ",
    );
    let source = source
        .replace('\n', "\r\n")
        .trim_end_matches("\r\n")
        .to_owned();
    let mut project = project(&source);
    let archive = project.to_zip().unwrap();
    assert_eq!(
        Project::from_zip(&Yonaki, &archive)
            .unwrap()
            .to_zip()
            .unwrap(),
        archive
    );
    let at = Location {
        file: "scenario/01.txt".into(),
        line: 10,
    };
    let bad = apply_edit(
        &Yonaki,
        &mut project,
        Edit::EditOption {
            at: at.clone(),
            expect: "wrong revision".into(),
            text: "進む".into(),
            target: "finish".into(),
        },
    );
    assert!(bad.unwrap_err().starts_with("Conflict"));
    apply_edit(
        &Yonaki,
        &mut project,
        Edit::EditOption {
            at,
            expect: "  >  {seen}  近づく  ->  question   ".into(),
            text: "進む".into(),
            target: "finish".into(),
        },
    )
    .unwrap();
    assert_eq!(
        project.text("scenario/01.txt").unwrap(),
        source.replace("近づく  ->  question", "進む  ->  finish")
    );
    assert_eq!(update_text("a\r\nb\nc", "a\nb\nc"), "a\r\nb\nc");
    assert_eq!(update_text(" a\r\nb\nc", " a\nb\n千尋"), " a\r\nb\n千尋");
    assert_eq!(
        update_text("a\r\nb\nc\r", "a\n千尋\n航\n"),
        "a\r\n千尋\n航\r"
    );
}

#[test]
fn graph_and_preview_follow_yonaki_control_flow() {
    let project = project(SOURCE);
    let (program, graph) = analyze(&Yonaki, &project);
    assert!(
        program
            .diagnostics
            .iter()
            .all(|d| d.severity != Severity::Error),
        "{:?}",
        program.diagnostics
    );
    assert!(
        graph
            .edges
            .iter()
            .any(|e| e.cycle && e.kind == "conditional")
    );
    assert!(graph.edges.iter().any(|e| e.kind == "fallthrough"));
    assert!(graph.edges.iter().any(|e| e.kind == "answer"));
    assert!(graph.edges.iter().any(|e| e.kind == "default_answer"));
    let mut preview = Preview::new(
        &Yonaki,
        &program,
        PreviewConfig {
            names: vec!["佐藤".into(), "花".into()],
            ..Default::default()
        },
    )
    .unwrap();
    assert_eq!(preview.frame().transition.as_deref(), Some("cut"));
    assert_eq!(preview.frame().figures[0].name, "guest");
    preview.step(&Yonaki, &program, Action::Next).unwrap();
    let frame = preview.frame();
    assert_eq!(frame.rows[0].text, "佐藤と花は窓を見た。");
    assert_eq!((frame.rows[0].x, frame.rows[0].y), (20, 18));
    assert_eq!(frame.tracks["bgm"], "notes");
    preview.step(&Yonaki, &program, Action::Next).unwrap();
    let frame = preview.frame();
    assert_eq!(
        frame
            .options
            .iter()
            .map(|o| o.text.as_str())
            .collect::<Vec<_>>(),
        ["近づく", "戻る"]
    );
    assert_eq!((frame.rows[2].x, frame.rows[2].y), (50, 50));
    preview
        .step(&Yonaki, &program, Action::Select { index: 0 })
        .unwrap();
    assert_eq!(preview.frame().rows[1].text, "近づく");
    preview.step(&Yonaki, &program, Action::Next).unwrap();
    assert_eq!(preview.frame().question.as_deref(), Some("その名は？"));
    preview
        .step(
            &Yonaki,
            &program,
            Action::Answer {
                text: "はな".into(),
            },
        )
        .unwrap();
    assert!(preview.frame().rain);
    preview.step(&Yonaki, &program, Action::Next).unwrap();
    assert_eq!(preview.frame().terminal.as_deref(), Some("Return to title"));
}

#[test]
fn typed_answer_clears_the_story_and_draws_its_prompt_on_line_zero() {
    let paragraph = "あ".repeat(90);
    let project = project(&format!(
        "*start\n{paragraph}\n@ask 航の名前は？\n> * -> finish\n"
    ));
    let (program, _) = analyze(&Yonaki, &project);
    let mut preview = Preview::new(
        &Yonaki,
        &program,
        PreviewConfig {
            names: vec!["佐藤".into(), "花".into()],
            ..Default::default()
        },
    )
    .unwrap();
    assert_eq!(preview.frame().rows.len(), 5);
    preview.step(&Yonaki, &program, Action::Next).unwrap();
    let frame = preview.frame();
    assert_eq!(frame.question.as_deref(), Some("佐藤の名前は？"));
    assert_eq!(frame.rows.len(), 1);
    assert_eq!((frame.rows[0].x, frame.rows[0].y), (20, 18));
    assert_eq!(frame.rows[0].text, "佐藤の名前は？");
    let svg = render_svg(&Yonaki.layout(), frame, &project);
    assert_eq!(svg.matches("<text ").count(), 1);
    assert!(svg.contains(r#"x="20" y="29""#));
    preview
        .step(&Yonaki, &program, Action::Answer { text: "花".into() })
        .unwrap();
    assert!(preview.frame().question.is_none());
    assert_eq!(preview.frame().rows[0].text, "静かな部屋。");
}

#[test]
fn palette_play_requires_an_animated_background_on_every_reachable_path() {
    let source = "*start\n@bg black cut\n@fx play 2\n@bg yumen cut\n@fx play 2\n\
                  @if seen finish\n@bg title_ink cut\n@fx play 2\n@goto finish\n\
                  *opening\n@goto finish\n";
    let mut project = project(source);
    project
        .replace_text(
            "scenario/02.txt",
            "*finish\n@fx play 2\n@end E01\n*unreachable\n@fx play 2\n@title\n".into(),
        )
        .unwrap();
    let (program, _) = analyze(&Yonaki, &project);
    let diagnostics: Vec<_> = program
        .diagnostics
        .iter()
        .filter(|d| d.code == "background_no_animation")
        .map(|d| {
            assert_eq!(d.severity, Severity::Error);
            assert!(d.message.contains("black"));
            (d.at.file.as_str(), d.at.line)
        })
        .collect();
    assert_eq!(
        diagnostics,
        [("scenario/01.txt", 3), ("scenario/02.txt", 2)]
    );
    project
        .replace_text(
            "scenario/01.txt",
            source
                .replace("@bg black cut", "@bg yumen cut")
                .replace("*opening", "*unused"),
        )
        .unwrap();
    let (program, _) = analyze(&Yonaki, &project);
    assert!(
        program
            .diagnostics
            .iter()
            .all(|d| d.severity != Severity::Error)
    );
}

#[test]
fn layout_and_reachability_diagnostics() {
    let repeated = "あ".repeat(140);
    let source = format!("*start\n{repeated}\n@title\n\n*lost\n@end E01\n");
    let (program, _) = analyze(&Yonaki, &project(&source));
    assert!(
        program
            .diagnostics
            .iter()
            .any(|d| d.code == "unreachable_ending")
    );
    // The second file also has an ending, but neither file can reach it.
    assert!(
        program
            .diagnostics
            .iter()
            .any(|d| d.code == "unreachable_scene" && d.at.line == 5)
    );
    let mut preview = Preview::new(&Yonaki, &program, Default::default()).unwrap();
    assert_eq!(preview.frame().rows.len(), 7);
    preview.step(&Yonaki, &program, Action::Next).unwrap();
    assert_eq!(preview.frame().rows.len(), 1);
    assert_eq!(preview.frame().rows[0].text.chars().count(), 14);

    let source = "*start\n😀\n@future foo\n@choice\n> broken\n> {seen} はい -> missing\n@title\n*bad-name\n*start\n";
    let (program, graph) = analyze(&Yonaki, &project(source));
    for code in [
        "unsupported_glyph",
        "unknown_command",
        "malformed_option",
        "dangling_target",
        "invalid_label",
        "duplicate_label",
    ] {
        assert!(program.diagnostics.iter().any(|d| d.code == code), "{code}");
    }
    assert!(!graph.scenes.iter().any(|s| s.reachable == Some(false)));
}

#[test]
fn cli_json_exit_codes_and_never_overwrites() {
    let dir = tempfile::tempdir().unwrap();
    let source = dir.path().join("script.txt");
    let output = dir.path().join("output.zip");
    std::fs::write(&source, "*start\n@goto missing\n").unwrap();
    std::fs::write(&output, b"original").unwrap();
    let cli = env!("CARGO_BIN_EXE_sfc-novel");
    let result = Command::new(cli)
        .arg("validate")
        .arg(&source)
        .output()
        .unwrap();
    assert_eq!(result.status.code(), Some(2));
    let report: serde_json::Value = serde_json::from_slice(&result.stdout).unwrap();
    assert_eq!(report["diagnostics"][0]["code"], "dangling_target");
    let result = Command::new(cli)
        .arg("export")
        .arg(&source)
        .arg(&output)
        .output()
        .unwrap();
    assert_eq!(result.status.code(), Some(4));
    assert_eq!(std::fs::read(output).unwrap(), b"original");
}
