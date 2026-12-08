use novel_core::{
    Action, Edit, Format, Location, Preview, PreviewConfig, Project, Severity, analyze, apply_edit,
    render_svg, update_text,
};
use std::{collections::BTreeSet, process::Command};
use yonaki_novel_format::Yonaki;

const SOURCE: &str = include_str!("../../tests/fixture/scenario/01.txt");
const FINISH: &str = include_str!("../../tests/fixture/scenario/02.txt");
const ENDINGS: &str = include_str!("../../tests/fixture/endings.txt");
const PNG: &[u8] = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\
    \x00\x00\x00\x0dIDAT\x78\x9c\x63\x60\x60\x60\xf8\x0f\x00\x01\x04\x01\x00\x5f\xe5\xc3\x4b\x00\x00\x00\x00IEND\xae\x42\x60\x82";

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
    assert_eq!((frame.rows[0].x, frame.rows[0].y), (12, 24));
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
    assert_eq!((frame.rows[2].x, frame.rows[2].y), (40, 56));
    preview
        .step(&Yonaki, &program, Action::Select { index: 0 })
        .unwrap();
    // the inline option chosen begins a new page
    assert_eq!(preview.frame().rows[0].text, "近づく");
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
    assert!(preview.frame().dark);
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
    assert_eq!((frame.rows[0].x, frame.rows[0].y), (12, 24));
    assert_eq!(frame.rows[0].text, "佐藤の名前は？");
    let svg = render_svg(&Yonaki.layout(), frame, &project);
    assert_eq!(svg.matches("<text ").count(), 1);
    assert!(svg.contains(r#"x="12" y="35""#));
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
    project
        .insert("sil/guest.png".into(), PNG.to_vec())
        .unwrap();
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
    let source = "*start\n@bg black cut\n@fx play 2\n@bg title_ink cut\n@fx play 2\n\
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
                .replace("@bg black cut", "@bg title_ink cut")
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
        (
            choice.replace("{seen}", "{cleared_test}"),
            true,
            Some("fall_off_end"),
        ),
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
fn validation_follows_both_values_of_an_unknown_global_flag() {
    let dir = tempfile::tempdir().unwrap();
    let source = dir.path().join("script.txt");
    std::fs::write(dir.path().join("endings.txt"), ENDINGS).unwrap();
    let cli = env!("CARGO_BIN_EXE_sfc-novel");
    for (script, valid) in [
        (
            "*start\n@goto test\n*safe\n@title\n*test\n@ifg E01 safe\n",
            false,
        ),
        ("*start\n@ifg E01 empty\n@title\n*empty\n", false),
        (
            "*start\n@ifg E01 set\n@ifg E01 empty\n@title\n*set\n@ifg E01 safe\n@goto empty\n*safe\n@title\n*empty\n",
            true,
        ),
        (
            "*start\n@choice\n> {E01} 続ける -> safe\n@ifg E01 empty\n*safe\n@title\n*empty\n",
            true,
        ),
        (
            "*start\n@choice\n> {!E01} 続ける -> test\n@title\n*test\n@ifg E01 empty\n@title\n*empty\n",
            true,
        ),
        (
            "*start\n@setg cleared_test\n@ifg cleared_test safe\n@goto empty\n*safe\n@title\n*empty\n",
            true,
        ),
        (
            "*start\n@title\n*demo\n@setg cleared_test\n@ifg cleared_test safe\n@goto empty\n*safe\n@title\n*empty\n",
            false,
        ),
    ] {
        std::fs::write(&source, script).unwrap();
        let result = Command::new(cli)
            .arg("validate")
            .arg(dir.path())
            .output()
            .unwrap();
        let report: serde_json::Value = serde_json::from_slice(&result.stdout).unwrap();
        assert_eq!(
            result.status.code(),
            Some(if valid { 0 } else { 2 }),
            "{script}\n{report}"
        );
        assert_eq!(
            report["diagnostics"]
                .as_array()
                .unwrap()
                .iter()
                .any(|d| d["code"] == "fall_off_end"),
            !valid,
            "{script}"
        );
    }
}

#[test]
fn cli_rejects_an_option_edit_that_exposes_eof_behind_a_global_flag() {
    let dir = tempfile::tempdir().unwrap();
    let source = dir.path().join("script.txt");
    let script = "*start\n@ifg E01 choose\n@title\n*choose\n@choice\n> 続ける -> done\n*done\n@title\n*empty\n";
    std::fs::write(&source, script).unwrap();
    let edits = dir.path().join("edits.json");
    std::fs::write(&edits, r#"[{"op":"edit_option","at":{"file":"script.txt","line":6},"expect":"> 続ける -> done","text":"続ける","target":"empty"}]"#).unwrap();
    let output = dir.path().join("output.zip");
    let result = Command::new(env!("CARGO_BIN_EXE_sfc-novel"))
        .arg("edit")
        .arg(&source)
        .arg(&edits)
        .arg("--output")
        .arg(&output)
        .output()
        .unwrap();
    assert_eq!(result.status.code(), Some(2));
    let report: serde_json::Value = serde_json::from_slice(&result.stdout).unwrap();
    assert!(
        report["diagnostics"]
            .as_array()
            .unwrap()
            .iter()
            .any(|d| d["code"] == "fall_off_end"),
        "{report}"
    );
    assert!(!output.exists());
    assert_eq!(std::fs::read_to_string(source).unwrap(), script);
}

#[test]
fn readonly_entries_exit_at_questions_and_endings() {
    let source = "*start\n@title\n*opening\n@goto question\n*demo\n@end E02\n\
                  *demo2\n@goto question\n\
                  *question\n@ask その名は？\n> 航 -> finish\n> * -> finish\n";
    let mut project = project(source);
    project
        .replace_text("endings.txt", format!("{ENDINGS}E02 bad test 夢\n"))
        .unwrap();
    let (program, graph) = analyze(&Yonaki, &project);
    let reached = |name: &str| {
        graph
            .scenes
            .iter()
            .find(|s| s.labels == [name])
            .unwrap()
            .reachable
    };
    assert_eq!(reached("question"), Some(true));
    assert_eq!(reached("demo"), Some(true));
    assert_eq!(reached("demo2"), Some(true));
    assert_eq!(reached("finish"), Some(false));
    let endings: Vec<_> = program
        .diagnostics
        .iter()
        .filter(|d| d.code == "unreachable_ending")
        .map(|d| d.message.as_str())
        .collect();
    assert_eq!(endings.len(), 2);
    assert!(endings.iter().any(|message| message.contains("E01")));
    assert!(endings.iter().any(|message| message.contains("E02")));
    for entry in ["opening", "demo", "demo2"] {
        let preview = Preview::new(
            &Yonaki,
            &program,
            PreviewConfig {
                entry: Some(entry.into()),
                ..Default::default()
            },
        )
        .unwrap();
        assert_eq!(preview.frame().terminal.as_deref(), Some("Return to title"));
        assert!(preview.frame().question.is_none());
    }

    project
        .replace_text(
            "scenario/01.txt",
            source.replace("@title", "@goto question"),
        )
        .unwrap();
    let (program, graph) = analyze(&Yonaki, &project);
    assert!(
        graph
            .scenes
            .iter()
            .any(|s| s.labels == ["finish"] && s.reachable == Some(true))
    );
    assert!(
        program
            .diagnostics
            .iter()
            .all(|d| d.code != "unreachable_ending" || d.message.contains("E02"))
    );
    let mut preview = Preview::new(&Yonaki, &program, Default::default()).unwrap();
    assert_eq!(preview.frame().question.as_deref(), Some("その名は？"));
    preview
        .step(&Yonaki, &program, Action::Answer { text: "航".into() })
        .unwrap();
    preview.step(&Yonaki, &program, Action::Next).unwrap();
    assert_eq!(
        preview.frame().terminal.as_deref(),
        Some("Ending E01 · おわり")
    );
}

#[test]
fn readonly_entries_follow_the_first_visible_choice() {
    let prior_text = "あ".repeat(90);
    let wrapped_option = "あ".repeat(18);
    for (entry, choice) in [("demo", "@choice"), ("opening", "@choice inline")] {
        for normal_play in [false, true] {
            let start = if normal_play {
                "@goto choose"
            } else {
                "@title"
            };
            let source = format!(
                "*start\n{start}\n*{entry}\n*choose\n{prior_text}\nどちらへ？\n{choice}\n\
                 > {{E01}} はい -> first\n> いいえ -> second\n> {wrapped_option} -> third\n\
                 *first\nはい。\n@title\n*second\n@ifg E01 second_when_set\n\
                 @choice\n> {{E01}} 進む -> second_when_set\n*all_hidden\n静かな部屋。\n@title\n\
                 *third\n@title\n*second_when_set\n@title\n"
            );
            let (program, graph) = analyze(&Yonaki, &project(&source));
            for (label, expected) in [
                ("first", true),
                ("second", true),
                ("all_hidden", true),
                ("third", normal_play),
                ("second_when_set", normal_play),
            ] {
                let scene = graph.scenes.iter().find(|s| s.labels == [label]).unwrap();
                assert_eq!(scene.reachable, Some(expected), "{entry}, {start}: {label}");
                assert_eq!(
                    program
                        .diagnostics
                        .iter()
                        .any(|d| d.code == "unreachable_scene" && d.at == scene.at),
                    !expected,
                    "{entry}, {start}: {label}"
                );
            }

            for (globals, target, text) in [
                (BTreeSet::new(), "second", "静かな部屋。"),
                (BTreeSet::from(["E01".into()]), "first", "はい。"),
            ] {
                let mut preview = Preview::new(
                    &Yonaki,
                    &program,
                    PreviewConfig {
                        entry: Some(entry.into()),
                        globals,
                        ..Default::default()
                    },
                )
                .unwrap();
                preview.step(&Yonaki, &program, Action::Next).unwrap();
                preview.step(&Yonaki, &program, Action::Next).unwrap();
                let frame = preview.frame();
                let options = &frame.options;
                assert_eq!(options.len(), 1, "{entry}: {target}");
                assert_eq!((options[0].index, options[0].target.as_str()), (0, target));
                let rows: Vec<_> = frame.rows.iter().map(|row| row.text.as_str()).collect();
                let mut expected = Vec::new();
                if entry == "opening" {
                    expected.push("どちらへ？");
                }
                if target == "first" {
                    expected.extend(["Ａ", "はい", "Ｂ", "いいえ", "Ｃ"]);
                } else {
                    expected.extend(["Ａ", "いいえ", "Ｂ"]);
                }
                let first_line = "あ".repeat(16);
                expected.extend([first_line.as_str(), "ああ"]);
                assert_eq!(rows, expected, "{entry}: {target}");
                assert_eq!(
                    preview
                        .step(&Yonaki, &program, Action::Select { index: 1 })
                        .unwrap_err(),
                    "Choice index is out of range"
                );
                preview
                    .step(&Yonaki, &program, Action::Select { index: 0 })
                    .unwrap();
                if entry == "opening" {
                    let rows: Vec<_> = preview
                        .frame()
                        .rows
                        .iter()
                        .map(|row| row.text.as_str())
                        .collect();
                    let echo = if target == "first" {
                        "はい"
                    } else {
                        "いいえ"
                    };
                    // the option chosen begins a new page
                    assert_eq!(rows, [echo]);
                    preview.step(&Yonaki, &program, Action::Next).unwrap();
                }
                assert!(preview.frame().options.is_empty());
                assert_eq!(preview.frame().rows.last().unwrap().text, text);
            }
        }
    }
}

#[test]
fn unreadable_art_is_diagnosed_and_excluded_from_preview() {
    let mut project = project("*start\n@bg room cut\n@sil guest c\n@title\n");
    project
        .insert("bg/room.png".into(), b"plain text".to_vec())
        .unwrap();
    project
        .insert("sil/guest.png".into(), PNG[..41].to_vec())
        .unwrap();
    let (program, _) = analyze(&Yonaki, &project);
    let unreadable: Vec<_> = program
        .diagnostics
        .iter()
        .filter(|d| d.code == "unreadable_image")
        .map(|d| (d.at.file.as_str(), d.at.line))
        .collect();
    assert_eq!(unreadable, [("bg/room.png", 1), ("sil/guest.png", 1)]);
    assert!(program.assets.iter().all(|asset| asset.path.is_none()));
    let preview = Preview::new(&Yonaki, &program, Default::default()).unwrap();
    let svg = render_svg(&Yonaki.layout(), preview.frame(), &project);
    assert!(!svg.contains("<image "));

    // A broken duplicate may not mask a usable image.
    project
        .insert("other/bg/room.png".into(), PNG.to_vec())
        .unwrap();
    let (program, _) = analyze(&Yonaki, &project);
    let preview = Preview::new(&Yonaki, &program, Default::default()).unwrap();
    assert_eq!(
        preview.frame().background_path.as_deref(),
        Some("other/bg/room.png")
    );
    assert!(
        render_svg(&Yonaki.layout(), preview.frame(), &project).contains("data:image/png;base64,")
    );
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
    let repeated = "あ".repeat(8 * 19 + 14);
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
    assert_eq!(preview.frame().rows.len(), 8);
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
fn reachability_uses_feasible_flag_states() {
    for (path, expected) in [
        ("@clr locked\n@if locked ending\n@title\n", Some(false)),
        ("@set locked\n@ifnot locked ending\n@title\n", Some(false)),
        (
            "@if locked unknown\n@title\n*unknown\n@future foo\n@title\n",
            Some(false),
        ),
        ("@ifg E01 ending\n@title\n", Some(true)),
        (
            "@clrg cleared_test\n@ifg cleared_test ending\n@title\n",
            Some(false),
        ),
        (
            "@ifg E01 safe\n@ifg E01 ending\n*safe\n@title\n",
            Some(false),
        ),
        (
            "@set locked\n@choice\n> {locked} 続ける -> safe\n@goto ending\n*safe\n@title\n",
            Some(false),
        ),
        (
            "@choice\n> {locked} 続ける -> ending\n> 戻る -> safe\n*safe\n@title\n",
            Some(false),
        ),
        (
            "@choice\n> {E01} 続ける -> safe\n@ifg E01 ending\n*safe\n@title\n",
            Some(false),
        ),
        ("@future foo\n@title\n", None),
    ] {
        let source = format!("*start\n{path}*ending\n@end E01\n");
        let (program, graph) = analyze(&Yonaki, &project(&source));
        let ending = graph
            .scenes
            .iter()
            .find(|scene| scene.labels == ["ending"])
            .unwrap();
        assert_eq!(ending.reachable, expected, "{source}");
        assert_eq!(
            program
                .diagnostics
                .iter()
                .any(|d| d.code == "unreachable_scene" && d.at == ending.at),
            expected == Some(false),
            "{source}"
        );
        assert_eq!(
            program
                .diagnostics
                .iter()
                .any(|d| d.code == "unreachable_ending"),
            expected == Some(false),
            "{source}"
        );
    }
}

#[test]
fn scenario_only_import_keeps_yonaki_unlock_routes_reachable() {
    let scenario =
        std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../data/yonaki/scenario");
    let result = Command::new(env!("CARGO_BIN_EXE_sfc-novel"))
        .arg("graph")
        .arg(scenario)
        .output()
        .unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let graph: serde_json::Value = serde_json::from_slice(&result.stdout).unwrap();
    for label in ["oyura_start", "chizuru_start"] {
        let scene = graph["scenes"]
            .as_array()
            .unwrap()
            .iter()
            .find(|s| s["labels"].as_array().unwrap().iter().any(|l| l == label))
            .unwrap();
        assert_eq!(scene["reachable"], true, "{label}");
    }
}

#[test]
fn scenario_only_demo_draws_all_choices_but_accepts_only_the_first() {
    use serde_json::{Value, json};

    let scenario =
        std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../data/yonaki/scenario");
    let dir = tempfile::tempdir().unwrap();
    let trace = dir.path().join("trace.json");
    let run = |index| {
        let mut actions = vec![json!({"action": "next"}); 23];
        actions.push(json!({"action": "select", "index": index}));
        std::fs::write(
            &trace,
            json!({"entry": "demo", "actions": actions}).to_string(),
        )
        .unwrap();
        Command::new(env!("CARGO_BIN_EXE_sfc-novel"))
            .arg("preview")
            .arg(&scenario)
            .arg("--trace")
            .arg(&trace)
            .output()
            .unwrap()
    };

    let result = run(0);
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let frames: Vec<Value> = serde_json::from_slice(&result.stdout).unwrap();
    let choice = &frames[23];
    assert_eq!(
        choice["at"],
        json!({"file": "00_prologue.txt", "line": 118})
    );
    let layout = Yonaki.layout();
    let choice_rows: Vec<_> = choice["rows"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|row| row["x"] == layout.choice_x || row["x"] == layout.choice_letter_x)
        .map(|row| row["text"].as_str().unwrap())
        .collect();
    assert_eq!(
        choice_rows,
        [
            "Ａ",
            "僕は、傘を開いてバスを降りた。",
            "Ｂ",
            "やっぱり、このまま引き返したく",
            "なった。",
        ]
    );
    let options = choice["options"].as_array().unwrap();
    assert_eq!(options.len(), 1);
    assert_eq!(options[0]["index"], 0);
    assert_eq!(options[0]["target"], "pro_walk");
    // the option chosen begins a new page
    assert_eq!(
        frames[24]["rows"].as_array().unwrap()[0]["text"],
        "僕は、傘を開いてバスを降りた。"
    );

    let rejected = run(1);
    assert_eq!(rejected.status.code(), Some(2));
    assert_eq!(
        serde_json::from_slice::<Value>(&rejected.stderr).unwrap(),
        json!({"error": "Choice index is out of range"})
    );
}

#[test]
fn scenario_only_flags_preserve_local_writes_and_correlate_global_tests() {
    let source = "*start\n@if seen local_path\n@choice\n\
                  > {unlock} 続ける -> gated\n> 戻る -> stop\n\
                  *gated\n@ifg unlock stop\n@goto inconsistent\n\
                  *local_path\n@set seen\n*inconsistent\n@title\n*stop\n@title\n";
    let mut project = Project::default();
    project
        .insert("script.txt".into(), source.as_bytes().to_vec())
        .unwrap();
    let (_, graph) = analyze(&Yonaki, &project);
    for (label, expected) in [
        ("gated", true),
        ("local_path", false),
        ("inconsistent", false),
    ] {
        let scene = graph.scenes.iter().find(|s| s.labels == [label]).unwrap();
        assert_eq!(scene.reachable, Some(expected), "{label}");
    }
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
