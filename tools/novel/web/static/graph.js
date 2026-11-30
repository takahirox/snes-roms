const ns = "http://www.w3.org/2000/svg";

export function element(tag, text, attrs = {}) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
  return node;
}

export function button(text, action, attrs = {}) {
  const node = element("button", text, {type: "button", ...attrs});
  node.addEventListener("click", action);
  return node;
}

function svg(tag, attrs) {
  const node = document.createElementNS(ns, tag);
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
  return node;
}

const names = {
  choice: "Choice", inline_choice: "Inline choice", conditional: "Conditional jump",
  fallthrough: "Fallthrough", default_answer: "Default answer", answer: "Typed answer", jump: "Jump"
};

function label(scene) {
  return scene.labels.length ? scene.labels.map(name => `*${name}`).join(", ") : `Line ${scene.at.line}`;
}

export class BranchView {
  constructor(jump, edit) {
    this.jump = jump;
    this.edit = edit;
    this.chapter = document.querySelector("#graph-chapter");
    this.board = document.querySelector("#graph-board");
    this.detail = document.querySelector("#scene-detail");
    this.chapter.addEventListener("change", () => {
      this.selected = undefined;
      this.draw();
    });
  }

  set(report, file) {
    this.graph = report.graph;
    this.byId = new Map(this.graph.scenes.map(scene => [scene.id, scene]));
    this.groups = new Map();
    for (const scene of this.graph.scenes) {
      const key = this.group(scene);
      if (!this.groups.has(key)) this.groups.set(key, []);
      this.groups.get(key).push(scene);
    }
    const previous = this.chapter.value;
    this.chapter.replaceChildren(...Array.from(this.groups, ([key, scenes]) => {
      const scene = scenes[0];
      const fileName = scene.at.file.split("/").at(-1);
      return element("option", scene.chapter ? `${scene.chapter} · ${fileName}` : fileName, {value: key});
    }));
    if (this.groups.has(previous)) this.chapter.value = previous;
    else this.forFile(file);
    this.draw();
  }

  group(scene) {
    return JSON.stringify([scene.at.file, scene.chapter]);
  }

  forFile(file) {
    const scenes = this.graph?.scenes ?? [];
    const first = scenes.find(scene => scene.at.file === file);
    if (first && !this.groups.get(this.chapter.value)?.some(scene => scene.at.file === file)) {
      this.chapter.value = this.group(first);
      this.selected = first.id;
      this.draw();
    }
  }

  focus(id) {
    const scene = this.byId.get(id);
    if (!scene) return;
    this.chapter.value = this.group(scene);
    this.selected = id;
    this.draw();
    this.board.querySelector('[aria-pressed="true"]')?.scrollIntoView({block: "nearest", inline: "nearest"});
  }

  draw() {
    const scenes = this.groups.get(this.chapter.value) ?? [];
    this.board.replaceChildren();
    this.detail.replaceChildren();
    if (!scenes.length) return;
    if (!scenes.some(scene => scene.id === this.selected)) this.selected = scenes[0].id;
    const cols = Math.min(3, scenes.length);
    const width = cols * 190 + 24;
    const height = Math.ceil(scenes.length / cols) * 108 + 24;
    const positions = new Map(scenes.map((scene, i) => [scene.id, [22 + i % cols * 190, 22 + Math.floor(i / cols) * 108]]));
    this.board.style.width = width + "px";
    this.board.style.height = height + "px";
    const wires = svg("svg", {width, height, "aria-hidden": "true"});
    const defs = svg("defs", {});
    const arrow = svg("marker", {id: "arrow", viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 5, markerHeight: 5, orient: "auto"});
    arrow.append(svg("path", {d: "M0 0L10 5L0 10z", fill: "#63708c"}));
    defs.append(arrow);
    wires.append(defs);
    for (const edge of this.graph.edges) {
      if (!positions.has(edge.from) || !positions.has(edge.to)) continue;
      const [x1, y1] = positions.get(edge.from);
      const [x2, y2] = positions.get(edge.to);
      const d = edge.from === edge.to
        ? `M ${x1 + 152} ${y1 + 18} c 45 -32 45 65 1 25`
        : `M ${x1 + 76} ${y1 + 62} C ${x1 + 76} ${y1 + 103}, ${x2 + 76} ${y2 - 25}, ${x2 + 76} ${y2}`;
      wires.append(svg("path", {d, fill: "none", stroke: edge.cycle ? "#86506b" : "#63708c",
        "stroke-dasharray": edge.conditions.length ? "4 3" : "none", "marker-end": "url(#arrow)"}));
    }
    this.board.append(wires);
    for (const scene of scenes) {
      const current = scene.id === this.selected;
      const card = button(undefined, () => {
        this.focus(scene.id);
        this.board.querySelector('[aria-pressed="true"]')?.focus({preventScroll: true});
      }, {class: "graph-node" + (scene.reachable === false ? " unreachable" : ""), "aria-pressed": current});
      const [x, y] = positions.get(scene.id);
      card.style.left = x + "px";
      card.style.top = y + "px";
      card.append(element("strong", label(scene)), element("span", scene.terminal ?? (scene.entry ? "Entry" : `Line ${scene.at.line}`)));
      this.board.append(card);
    }
    this.showScene(this.byId.get(this.selected));
  }

  showScene(scene) {
    this.detail.append(element("h2", label(scene)), button("Open scene in source", () => this.jump(scene.at)));
    if (scene.terminal) this.detail.append(element("p", scene.terminal));
    if (scene.reachable === false) this.detail.append(element("p", "Unreachable from the entry points", {class: "warning"}));
    const edges = this.graph.edges.filter(edge => edge.from === scene.id);
    const list = element("ul", undefined, {class: "edge-list"});
    for (const edge of edges) {
      const li = element("li");
      const conditions = edge.conditions.map(({flag, negated, global}) => `${negated ? "!" : ""}${flag}${global ? " (global)" : ""}`).join(" and ");
      const name = [names[edge.kind], edge.text, conditions && `if ${conditions}`, edge.cycle && "loop"].filter(Boolean).join(" · ");
      li.append(element("span", name));
      const target = this.byId.get(edge.to);
      if (target) li.append(button("→ " + (edge.target ? `*${edge.target}` : label(target)), () => this.focus(target.id)));
      else li.append(element("span", edge.target ? `→ missing *${edge.target}` : "→ end of script", {class: "error-text"}));
      li.append(button("Source", () => this.jump(edge.at), {"aria-label": `Open ${edge.kind} source at line ${edge.at.line}`}));
      if (edge.text !== null) li.append(button("Edit option", () => this.edit(edge)));
      list.append(li);
    }
    this.detail.append(list);
  }
}
