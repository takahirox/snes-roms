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
fn graph_keeps_fallthrough_between_files_without_labels_or_chapters() {
    let mut project = project("*start\n@chapter 第一章\n静かな部屋。\n");
    project
        .replace_text("scenario/02.txt", "扉を開く。\n@title\n".into())
        .unwrap();
    let (program, graph) = analyze(&Yonaki, &project);
    assert!(
        program
            .diagnostics
            .iter()
            .all(|d| d.severity != Severity::Error)
    );
    assert_eq!(graph.scenes.len(), 2);
    assert_eq!(graph.scenes[0].at.file, "scenario/01.txt");
    assert_eq!(graph.scenes[0].chapter.as_deref(), Some("第一章"));
    assert_eq!(graph.scenes[1].at.file, "scenario/02.txt");
    assert_eq!(graph.scenes[1].at.line, 1);
    assert_eq!(graph.scenes[1].chapter, None);
    assert_eq!(graph.scenes[1].reachable, Some(true));
    assert_eq!(graph.edges.len(), 1);
    let edge = &graph.edges[0];
    assert_eq!((edge.from, edge.to, edge.kind), (0, Some(1), "fallthrough"));
    assert_eq!(
        (edge.at.file.as_str(), edge.at.line),
        ("scenario/01.txt", 3)
    );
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
fn fade_out_blanks_the_display_until_text_restores_the_picture() {
    let mut project = project(
        "*start\n@bg white cut\n@sil guest c red\n静かな部屋。\n@fx out 3\n扉を開く。\n@title\n",
    );
    project.insert("sil/guest.png".into(), vec![0]).unwrap();
    let (program, _) = analyze(&Yonaki, &project);
    let layout = Yonaki.layout();
    let mut preview = Preview::new(&Yonaki, &program, Default::default()).unwrap();
    preview.step(&Yonaki, &program, Action::Next).unwrap();
    assert_eq!(preview.frame().rows[0].text, "静かな部屋。");
    preview.step(&Yonaki, &program, Action::Next).unwrap();
    let frame = preview.frame();
    assert!(frame.blanked);
    assert_eq!(frame.cues, ["out 3"]);
    let faded = render_svg(&layout, frame, &project);
    assert!(faded.contains(r#"fill="black""#));
    assert!(!faded.contains("<image "));
    assert!(!faded.contains("#ffffff"));
    assert!(!faded.contains("<text "));

    preview.step(&Yonaki, &program, Action::Next).unwrap();
    let frame = preview.frame();
    assert!(!frame.blanked);
    assert_eq!(frame.background, "white");
    assert_eq!(frame.figures[0].name, "guest");
    assert_eq!(frame.rows[1].text, "扉を開く。");
    let resumed = render_svg(&layout, frame, &project);
    assert!(resumed.contains("#ffffff"));
    assert!(resumed.contains("<image "));
    assert!(resumed.contains("扉を開く。"));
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
fn choice_fallthrough_agrees_between_graph_and_palette_validation() {
    let mut project = project("*start\n@goto choose\n*finish\n@title\n");
    let choice = "*choose\n@choice\n> {seen} はい -> finish\n";
    let exhaustive = format!("{choice}> {{!seen}} いいえ -> finish\n");
    for (source, fallthrough, error) in [
        (exhaustive.clone(), false, None),
        (
            "*choose\n@choice\n> {seen} {ready} はい -> finish\n\
             > {!seen} いいえ -> finish\n> {!ready} 戻る -> finish\n"
                .into(),
            false,
            None,
        ),
        (choice.into(), true, Some("fall_off_end")),
        (choice.replace("{seen}", "{cleared_test}"), true, None),
        (format!("{exhaustive}@fx play 2\n@title\n"), false, None),
        (
            format!("{choice}@fx play 2\n@title\n"),
            true,
            Some("background_no_animation"),
        ),
    ] {
        project.replace_text("scenario/02.txt", source).unwrap();
        let (program, graph) = analyze(&Yonaki, &project);
        let scene = graph
            .scenes
            .iter()
            .find(|s| s.labels == ["choose"])
            .unwrap();
        assert_eq!(
            graph
                .edges
                .iter()
                .any(|e| e.from == scene.id && e.kind == "fallthrough"),
            fallthrough
        );
        assert_eq!(
            program
                .diagnostics
                .iter()
                .any(|d| d.code == "choice_all_gated"),
            fallthrough
        );
        assert_eq!(
            program
                .diagnostics
                .iter()
                .filter(|d| d.severity == Severity::Error)
                .map(|d| d.code)
                .collect::<Vec<_>>(),
            error.into_iter().collect::<Vec<_>>()
        );
    }
}

#[test]
fn final_choice_with_a_known_visible_option_validates() {
    let dir = tempfile::tempdir().unwrap();
    let source = dir.path().join("script.txt");
    let script = "*start\n@set seen\n@goto choose\n*done\n@title\n\
                  *choose\n@choice\n> {seen} 続ける -> done\n";
    std::fs::write(&source, script).unwrap();
    let cli = env!("CARGO_BIN_EXE_sfc-novel");
    let result = Command::new(cli)
        .arg("validate")
        .arg(&source)
        .output()
        .unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stdout)
    );

    let result = Command::new(cli)
        .arg("preview")
        .arg(&source)
        .output()
        .unwrap();
    assert!(result.status.success());
    let frames: serde_json::Value = serde_json::from_slice(&result.stdout).unwrap();
    assert_eq!(frames[0]["options"][0]["text"], "続ける");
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
