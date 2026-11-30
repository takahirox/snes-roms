use crate::{Condition, Location, Op, OptionLine, Program};
use serde::Serialize;
use std::collections::{BTreeMap, BTreeSet};
use std::rc::Rc;

#[derive(Serialize)]
pub struct Scene {
    pub id: usize,
    pub at: Location,
    pub labels: Vec<String>,
    pub chapter: Option<String>,
    pub entry: bool,
    pub reachable: Option<bool>,
    pub terminal: Option<String>,
}

#[derive(Serialize)]
pub struct Edge {
    pub from: usize,
    pub to: Option<usize>,
    pub kind: &'static str,
    pub at: Location,
    pub text: Option<String>,
    pub target: Option<String>,
    pub conditions: Vec<Condition>,
    pub cycle: bool,
}

#[derive(Default, Serialize)]
pub struct Graph {
    pub scenes: Vec<Scene>,
    pub edges: Vec<Edge>,
}

pub fn choice_can_fall_through(options: &[OptionLine]) -> bool {
    // Try to assign at least one false condition per option. Local and global
    // flags with the same name are independent.
    fn can_hide_all<'a>(
        options: &'a [OptionLine],
        flags: &mut BTreeMap<(&'a str, bool), bool>,
        budget: &mut usize,
    ) -> bool {
        let Some((option, rest)) = options.split_first() else {
            return true;
        };
        if option.conditions.iter().any(|condition| {
            flags.get(&(condition.flag.as_str(), condition.global)) == Some(&condition.negated)
        }) {
            return can_hide_all(rest, flags, budget);
        }
        if *budget == 0 {
            // Keep fallthrough possible when the search limit is reached.
            return true;
        }
        *budget -= 1;
        option.conditions.iter().any(|condition| {
            let flag = (condition.flag.as_str(), condition.global);
            if flags.contains_key(&flag) {
                return false;
            }
            flags.insert(flag, condition.negated);
            let hidden = can_hide_all(rest, flags, budget);
            flags.remove(&flag);
            hidden
        })
    }

    // Bound recursion for oversized choices. If even a subset cannot be
    // hidden, the full choice cannot fall through either.
    options.iter().all(|option| !option.conditions.is_empty())
        && can_hide_all(
            &options[..options.len().min(32)],
            &mut BTreeMap::new(),
            &mut 100_000,
        )
}

pub fn build_graph(program: &mut Program) -> Graph {
    let mut graph = Graph::default();
    let mut labels = BTreeMap::new();
    let mut by_position = BTreeMap::<usize, Vec<_>>::new();
    for label in &program.labels {
        labels
            .entry(label.name.clone())
            .or_insert(label.instruction);
        by_position
            .entry(label.instruction)
            .or_default()
            .push(label);
    }

    let len = program.instructions.len();
    if len == 0 && program.labels.is_empty() {
        return graph;
    }

    let mut boundaries = BTreeSet::from([0]);
    boundaries.extend(by_position.keys().copied());
    let mut previous_file = None;
    for (index, instruction) in program.instructions.iter().enumerate() {
        let file = Some(instruction.at.file.as_str());
        if file != previous_file || matches!(instruction.op, Op::Chapter { .. }) {
            boundaries.insert(index);
        }
        previous_file = file;
        if matches!(
            instruction.op,
            Op::Choice { .. } | Op::Ask { .. } | Op::Jump { .. } | Op::End { .. } | Op::Title
        ) && index + 1 < len
        {
            boundaries.insert(index + 1);
        }
    }
    let bounds: Vec<_> = boundaries.into_iter().collect();
    let node_ids: BTreeMap<_, _> = bounds.iter().copied().zip(0..).collect();
    let mut diagnostics = Vec::new();
    let mut graph_entries = Vec::new();
    let mut unknown = Vec::new();
    let mut chapter = None;
    let mut file = "";
    for (id, &start) in bounds.iter().enumerate() {
        let aliases = by_position.get(&start);
        let names: Vec<_> = aliases
            .into_iter()
            .flatten()
            .map(|label| label.name.clone())
            .collect();
        let end = bounds.get(id + 1).copied().unwrap_or(len);
        let block = &program.instructions[start..end];
        let first = block.first();
        let at = aliases
            .into_iter()
            .flatten()
            .find(|label| first.is_none_or(|instruction| label.at.file == instruction.at.file))
            .map(|label| &label.at)
            .or_else(|| first.map(|instruction| &instruction.at))
            .expect("scene source");
        if file != at.file {
            file = &at.file;
            chapter = None;
        }
        let entry = names
            .iter()
            .any(|n| program.entries.contains(n) && labels.get(n) == Some(&start));
        if entry {
            graph_entries.push(id);
        }
        for instruction in block {
            match &instruction.op {
                Op::Chapter { title } => chapter = Some(title.clone()),
                Op::Unknown => unknown.push(id),
                _ => {}
            }
        }
        let mut terminal = None;
        let mut add =
            |kind, at: &Location, text, target: Option<&String>, conditions: Vec<Condition>| {
                let to = if let Some(target) = target {
                    let found = labels
                        .get(target)
                        .and_then(|position| node_ids.get(position))
                        .copied();
                    if found.is_none() {
                        diagnostics.push((
                            at.clone(),
                            "dangling_target",
                            format!("Undefined label {target}"),
                        ));
                    }
                    found
                } else {
                    (id + 1 < bounds.len()).then_some(id + 1)
                };
                graph.edges.push(Edge {
                    from: id,
                    to,
                    kind,
                    at: at.clone(),
                    text,
                    target: target.cloned(),
                    conditions,
                    cycle: false,
                });
            };
        let tail = block.last();
        match tail.map(|inst| &inst.op) {
            Some(Op::Jump { target, condition }) => {
                let at = &tail.unwrap().at;
                let kind = if condition.is_some() {
                    "conditional"
                } else {
                    "jump"
                };
                add(
                    kind,
                    at,
                    None,
                    Some(target),
                    condition.iter().cloned().collect(),
                );
                if condition.is_some() {
                    add("fallthrough", at, None, None, vec![]);
                }
            }
            Some(Op::Choice { inline, options }) => {
                for option in options {
                    add(
                        if *inline { "inline_choice" } else { "choice" },
                        &option.at,
                        Some(option.source_text.clone()),
                        Some(&option.target),
                        option.conditions.clone(),
                    );
                }
                if choice_can_fall_through(options) {
                    add("fallthrough", &tail.unwrap().at, None, None, vec![]);
                }
            }
            Some(Op::Ask { options, .. }) => {
                for option in options {
                    add(
                        if option.default {
                            "default_answer"
                        } else {
                            "answer"
                        },
                        &option.at,
                        Some(option.source_text.clone()),
                        Some(&option.target),
                        vec![],
                    );
                }
            }
            Some(Op::End { id }) => terminal = Some(format!("Ending {id}")),
            Some(Op::Title) => terminal = Some("Title".into()),
            _ => add(
                "fallthrough",
                tail.map_or(at, |inst| &inst.at),
                None,
                None,
                vec![],
            ),
        }
        graph.scenes.push(Scene {
            id,
            at: at.clone(),
            labels: names,
            chapter: chapter.clone(),
            entry,
            reachable: None,
            terminal,
        });
    }

    let (forward, reverse) = adjacency(&graph);
    let seen = visit(&forward, &graph_entries);
    let uncertain = graph_entries.is_empty() || unknown.iter().any(|&id| seen[id]);
    if let Some(edge) = graph.edges.last().filter(|edge| {
        !uncertain && seen[edge.from] && edge.kind == "fallthrough" && edge.to.is_none()
    }) {
        let entries = program.entries.iter().filter_map(|name| {
            let id = *node_ids.get(labels.get(name)?)?;
            Some((id, program.readonly_entries.contains(name)))
        });
        if can_reach_eof(program, &graph, &bounds, entries) {
            diagnostics.push((
                edge.at.clone(),
                "fall_off_end",
                "Reachable path runs off the end of the scenario".into(),
            ));
        }
    }
    let components = components(&forward, &reverse);
    for edge in &mut graph.edges {
        edge.cycle = edge
            .to
            .is_some_and(|to| components[to] == components[edge.from]);
    }
    for (at, code, message) in diagnostics {
        program.error(&at, code, message);
    }
    let mut reached_endings = BTreeSet::new();
    for scene in &mut graph.scenes {
        let end = bounds.get(scene.id + 1).copied().unwrap_or(len);
        let start = bounds[scene.id];
        let ending = program.instructions[start..end]
            .last()
            .and_then(|i| match &i.op {
                Op::End { id } => Some(id.clone()),
                _ => None,
            });
        if scene.entry || seen[scene.id] {
            scene.reachable = Some(true);
            reached_endings.extend(ending);
        } else if !uncertain {
            scene.reachable = Some(false);
            if !scene.labels.is_empty() || ending.is_some() {
                let name = if scene.labels.is_empty() {
                    scene.terminal.as_deref().unwrap_or("Scene")
                } else {
                    &scene.labels.join(", ")
                };
                program.warn(
                    &scene.at,
                    "unreachable_scene",
                    format!("{name} is unreachable from the entry points"),
                );
            }
        }
    }
    if !uncertain {
        let unused: Vec<_> = program
            .endings
            .iter()
            .filter(|(id, _)| !reached_endings.contains(*id))
            .map(|(id, ending)| (id.clone(), ending.at.clone()))
            .collect();
        for (id, at) in unused {
            program.warn(
                &at,
                "unreachable_ending",
                format!("Ending {id} is unreachable from the entry points"),
            );
        }
    }
    graph
}

// Follow only paths supported by known flag values. Local flags start clear,
// while persistent flags are unknown until written on the path.
fn can_reach_eof(
    program: &Program,
    graph: &Graph,
    bounds: &[usize],
    entries: impl Iterator<Item = (usize, bool)>,
) -> bool {
    let mut outgoing = vec![Vec::new(); bounds.len()];
    for edge in &graph.edges {
        outgoing[edge.from].push(edge);
    }
    let mut pending: Vec<_> = entries
        .map(|(id, readonly)| (id, readonly, Rc::new(BTreeMap::new())))
        .collect();
    let mut visited = BTreeSet::new();
    // Bound exploration of loops with many different flag combinations.
    let limit = bounds.len().max(100_000);
    while let Some((id, readonly, mut flags)) = pending.pop() {
        if !visited.insert((id, readonly, Rc::clone(&flags))) {
            continue;
        }
        if visited.len() > limit {
            break;
        }
        let end = bounds
            .get(id + 1)
            .copied()
            .unwrap_or(program.instructions.len());
        let block = &program.instructions[bounds[id]..end];
        for instruction in block {
            if let Op::Flag { flag, global, set } = &instruction.op
                && (!global || !readonly)
            {
                let key = (flag.as_str(), *global);
                if !global && !set {
                    if flags.contains_key(&key) {
                        Rc::make_mut(&mut flags).remove(&key);
                    }
                } else if flags.get(&key) != Some(set) {
                    Rc::make_mut(&mut flags).insert(key, *set);
                }
            }
        }
        let test = |condition: &Condition| {
            flags
                .get(&(condition.flag.as_str(), condition.global))
                .copied()
                .or(if condition.global { None } else { Some(false) })
                .map(|set| set != condition.negated)
        };
        let tail = block.last().map(|instruction| &instruction.op);
        for edge in &outgoing[id] {
            let can_follow = match (tail, edge.kind) {
                (
                    Some(Op::Jump {
                        condition: Some(condition),
                        ..
                    }),
                    "fallthrough",
                ) => test(condition) == Some(false),
                (Some(Op::Choice { options, .. }), "fallthrough") => options.iter().all(|option| {
                    option
                        .conditions
                        .iter()
                        .any(|condition| test(condition) == Some(false))
                }),
                (Some(Op::Ask { .. }), _) => !readonly,
                _ => edge
                    .conditions
                    .iter()
                    .all(|condition| test(condition) == Some(true)),
            };
            if can_follow {
                match edge.to {
                    Some(to) => pending.push((to, readonly, Rc::clone(&flags))),
                    None if edge.kind == "fallthrough" => return true,
                    None => {}
                }
            }
        }
    }
    false
}

fn adjacency(graph: &Graph) -> (Vec<Vec<usize>>, Vec<Vec<usize>>) {
    let mut forward = vec![Vec::new(); graph.scenes.len()];
    let mut reverse = forward.clone();
    for edge in &graph.edges {
        if let Some(to) = edge.to {
            forward[edge.from].push(to);
            reverse[to].push(edge.from);
        }
    }
    (forward, reverse)
}

fn visit(adjacency: &[Vec<usize>], roots: &[usize]) -> Vec<bool> {
    let mut seen = vec![false; adjacency.len()];
    let mut pending = roots.to_vec();
    while let Some(node) = pending.pop() {
        if !std::mem::replace(&mut seen[node], true) {
            pending.extend(&adjacency[node]);
        }
    }
    seen
}

// Kosaraju's algorithm with explicit stacks, so a very long linear chapter
// does not consume the native or browser call stack.
fn components(forward: &[Vec<usize>], reverse: &[Vec<usize>]) -> Vec<usize> {
    let mut seen = vec![false; forward.len()];
    let mut order = Vec::new();
    for root in 0..forward.len() {
        let mut pending = vec![(root, false)];
        while let Some((node, finished)) = pending.pop() {
            if finished {
                order.push(node);
            } else if !std::mem::replace(&mut seen[node], true) {
                pending.push((node, true));
                pending.extend(forward[node].iter().map(|&to| (to, false)));
            }
        }
    }
    let mut groups = vec![usize::MAX; forward.len()];
    for root in order.into_iter().rev() {
        let mut pending = vec![root];
        while let Some(node) = pending.pop() {
            if groups[node] == usize::MAX {
                groups[node] = root;
                pending.extend(&reverse[node]);
            }
        }
    }
    groups
}
