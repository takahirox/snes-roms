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

struct Reachability {
    scenes: Vec<[bool; 2]>,
    eof: Option<Location>,
    uncertain: bool,
}

type FlagKey<'a> = (&'a str, bool);

#[derive(Clone, Default, PartialEq, Eq, PartialOrd, Ord)]
struct Flags<'a> {
    values: Rc<BTreeMap<FlagKey<'a>, bool>>,
    local_default: Option<bool>,
}

impl<'a> Flags<'a> {
    fn value(&self, key: FlagKey<'_>) -> Option<bool> {
        self.values
            .get(&key)
            .copied()
            .or(if key.1 { None } else { self.local_default })
    }

    fn write(&mut self, key: FlagKey<'a>, value: bool) {
        if self.value(key) != Some(value) {
            let values = Rc::make_mut(&mut self.values);
            if !key.1 && self.local_default == Some(value) {
                values.remove(&key);
            } else {
                values.insert(key, value);
            }
        }
    }

    fn retain_live(&mut self, live: &BTreeSet<FlagKey<'_>>) {
        if self.values.keys().any(|key| !live.contains(key)) {
            Rc::make_mut(&mut self.values).retain(|key, _| live.contains(key));
        }
    }

    fn test(&self, condition: &Condition) -> Option<bool> {
        self.value((&condition.flag, condition.global))
            .map(|value| value != condition.negated)
    }

    fn require(mut self, condition: &'a Condition, pass: bool) -> Option<Self> {
        match self.test(condition) {
            Some(known) if known != pass => return None,
            None => self.write(
                (&condition.flag, condition.global),
                pass != condition.negated,
            ),
            _ => {}
        }
        Some(self)
    }
}

// Every hidden option needs at least one false condition. Carry each feasible
// assignment to the next option and then to the fallthrough destination.
fn visit_hidden_choices<'a>(
    options: &'a [OptionLine],
    flags: Flags<'a>,
    budget: &mut usize,
    visit: &mut impl FnMut(Flags<'a>) -> bool,
) -> bool {
    let Some((option, rest)) = options.split_first() else {
        return visit(flags);
    };
    if *budget == 0 {
        return false;
    }
    *budget -= 1;
    if option
        .conditions
        .iter()
        .any(|c| flags.test(c) == Some(false))
    {
        return visit_hidden_choices(rest, flags, budget, visit);
    }
    option.conditions.iter().any(|condition| {
        flags
            .clone()
            .require(condition, false)
            .is_some_and(|flags| visit_hidden_choices(rest, flags, budget, visit))
    })
}

pub fn choice_can_fall_through(options: &[OptionLine]) -> bool {
    // Bound recursion for oversized choices. If even a subset cannot be
    // hidden, the full choice cannot fall through either.
    let mut budget = 100_000;
    options.iter().all(|option| !option.conditions.is_empty())
        && (visit_hidden_choices(
            &options[..options.len().min(32)],
            Flags::default(),
            &mut budget,
            &mut |_| true,
        ) || budget == 0)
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
        for instruction in block {
            if let Op::Chapter { title } = &instruction.op {
                chapter = Some(title.clone());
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
    let entries: Vec<_> = program
        .entries
        .iter()
        .filter_map(|name| {
            let id = *node_ids.get(labels.get(name)?)?;
            Some((id, program.readonly_entries.contains(name)))
        })
        .collect();
    let reachability = analyze_reachability(program, &graph, &bounds, &reverse, &entries);
    if let Some(at) = reachability.eof {
        diagnostics.push((
            at,
            "fall_off_end",
            "Reachable path runs off the end of the scenario".into(),
        ));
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
        let [played, readonly] = reachability.scenes[scene.id];
        if played || readonly {
            scene.reachable = Some(true);
        } else if !reachability.uncertain {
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
        if played {
            reached_endings.extend(ending);
        }
    }
    if !reachability.uncertain {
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

// Entry states that differ only in flags nobody can test before the next write
// are equivalent. Retain global flags across writes, which read-only entries skip.
fn live_flags<'a>(
    program: &'a Program,
    graph: &'a Graph,
    bounds: &[usize],
    reverse: &[Vec<usize>],
) -> Vec<BTreeSet<FlagKey<'a>>> {
    let writes: Vec<BTreeSet<_>> = bounds
        .iter()
        .copied()
        .zip(
            bounds
                .iter()
                .copied()
                .skip(1)
                .chain([program.instructions.len()]),
        )
        .map(|(start, end)| {
            program.instructions[start..end]
                .iter()
                .filter_map(|instruction| match &instruction.op {
                    Op::Flag {
                        flag,
                        global: false,
                        ..
                    } => Some((flag.as_str(), false)),
                    _ => None,
                })
                .collect()
        })
        .collect();
    let mut pending: Vec<_> = graph
        .edges
        .iter()
        .flat_map(|edge| {
            edge.conditions
                .iter()
                .map(|condition| (edge.from, (condition.flag.as_str(), condition.global)))
        })
        .collect();
    let mut live = vec![BTreeSet::new(); bounds.len()];
    while let Some((scene, key)) = pending.pop() {
        if !writes[scene].contains(&key) && live[scene].insert(key) {
            pending.extend(reverse[scene].iter().map(|&from| (from, key)));
        }
    }
    live
}

// Local flags start clear. Persistent flags may initially hold either value;
// a branch test or a write constrains the value for the rest of that path.
fn analyze_reachability(
    program: &Program,
    graph: &Graph,
    bounds: &[usize],
    reverse: &[Vec<usize>],
    entries: &[(usize, bool)],
) -> Reachability {
    let mut result = Reachability {
        scenes: vec![[false; 2]; bounds.len()],
        eof: None,
        uncertain: entries.is_empty(),
    };
    let live = live_flags(program, graph, bounds, reverse);
    let mut outgoing = vec![Vec::new(); bounds.len()];
    for edge in &graph.edges {
        outgoing[edge.from].push(edge);
    }
    let mut pending: Vec<_> = entries
        .iter()
        .map(|&(id, readonly)| {
            (
                id,
                readonly,
                Flags {
                    local_default: Some(false),
                    ..Flags::default()
                },
            )
        })
        .collect();
    let mut visited = BTreeSet::new();
    // Bound exploration of loops with many different flag combinations.
    let limit = bounds.len().max(100_000);
    let mut choice_budget = limit;
    'paths: while let Some((id, readonly, mut flags)) = pending.pop() {
        flags.retain_live(&live[id]);
        if !visited.insert((id, readonly, flags.clone())) {
            continue;
        }
        result.scenes[id][usize::from(readonly)] = true;
        if visited.len() > limit {
            result.uncertain = true;
            break;
        }
        let end = bounds
            .get(id + 1)
            .copied()
            .unwrap_or(program.instructions.len());
        let block = &program.instructions[bounds[id]..end];
        for instruction in block {
            match &instruction.op {
                Op::Flag { flag, global, set } if !global || !readonly => {
                    flags.write((flag, *global), *set);
                }
                Op::Unknown => {
                    // An unknown command may change flags or transfer control anywhere.
                    result.uncertain = true;
                    continue 'paths;
                }
                _ => {}
            }
        }
        let tail = block.last().map(|instruction| &instruction.op);
        if readonly && matches!(tail, Some(Op::Ask { .. } | Op::End { .. })) {
            continue;
        }
        for (index, edge) in outgoing[id].iter().enumerate() {
            let Some(flags) = edge
                .conditions
                .iter()
                .try_fold(flags.clone(), |flags, condition| {
                    flags.require(condition, true)
                })
            else {
                continue;
            };
            let mut follow = |flags| match edge.to {
                Some(to) => {
                    pending.push((to, readonly, flags));
                    false
                }
                None if edge.kind == "fallthrough" => {
                    result.eof.get_or_insert_with(|| edge.at.clone());
                    true
                }
                None => false,
            };
            match (tail, edge.kind) {
                (
                    Some(Op::Jump {
                        condition: Some(condition),
                        ..
                    }),
                    "fallthrough",
                ) => {
                    if let Some(flags) = flags.require(condition, false) {
                        follow(flags);
                    }
                }
                (Some(Op::Choice { options, .. }), kind) if readonly || kind == "fallthrough" => {
                    // Oversized choices already have a format error. Bound recursion.
                    if options.len() > 32 {
                        result.uncertain = true;
                    } else {
                        // Choice edges are ordered by option, with fallthrough last.
                        // Read-only entries select an option only if all earlier ones are hidden.
                        visit_hidden_choices(
                            &options[..index],
                            flags,
                            &mut choice_budget,
                            &mut follow,
                        );
                        result.uncertain |= choice_budget == 0;
                    }
                }
                _ => {
                    follow(flags);
                }
            }
        }
    }
    result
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
