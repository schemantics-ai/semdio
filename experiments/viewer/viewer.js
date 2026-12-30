"use strict";
const get = (id) => document.getElementById(id);
const data = JSON.parse(get("model").textContent);
const sheet = get("sheet");
const NS = "http://www.w3.org/2000/svg";
function build([tag, attrs, value, children]) {
  if (!["g", "polygon", "polyline", "path", "circle", "text"].includes(tag))
    throw Error("Invalid primitive");
  const node = document.createElementNS(NS, tag);
  for (const [name, v] of Object.entries(attrs)) {
    if (
      !/^(data-[a-z-]+|points|d|y|cx|cy|r|transform|font-size|text-anchor|dominant-baseline|stroke-width|stroke-dasharray|stroke|fill)$/.test(
        name,
      ) ||
      (["stroke", "fill"].includes(name) &&
        !["none", "currentColor", "red", "#be4118"].includes(v))
    )
      throw Error("Invalid SVG property");
    node.setAttribute(name, v);
  }
  if (value != null) node.textContent = value;
  for (const child of children) node.append(build(child));
  return node;
}
function html(tag, value) {
  const node = document.createElement(tag);
  node.textContent = value;
  return node;
}
function button(label, action) {
  const node = html("button", label);
  node.onclick = action;
  return node;
}
function field(label, value) {
  const row = html("div", "");
  row.className = "item";
  row.append(html("span", label), html("span", value));
  get("details").append(row);
}
const key = (id, type = "object") => JSON.stringify([type, id]);
const obj = (id) => key(id);
const line = (id) => key(id, "connection");
let previous = new Map(),
  records = new Map(),
  edges = new Map(),
  selected,
  current,
  mode = "";
let marked = new Set(),
  mounts = new Map(),
  labels = new Map();
function trace(start, filter) {
  if (!["pipe", "signal"].includes(filter)) throw Error("Unknown network");
  // Traverse only explicit connections. Show mounts separately in the inspector.
  const result = new Set(),
    queue = [start];
  while (queue.length) {
    const k = queue.pop();
    if (result.has(k)) continue;
    const record = records.get(k);
    if (!record || record.issues || (record.mode && record.mode !== filter))
      continue;
    result.add(k);
    for (const other of edges.get(k) || []) queue.push(other);
  }
  return [...result].map((k) => records.get(k));
}
function bounds(k) {
  const node = records.get(k)?.node;
  if (!node) return null;
  const { x, y, width, height } = node.getBBox();
  return { x, y, width, height };
}
function select(k, filter = "") {
  const record = records.get(k);
  if (!record) throw Error("Missing drawing ID");
  if (record.issues) filter = "";
  const network = filter ? trace(k, filter) : [];
  for (const node of marked) node.classList.remove("selected", "traced");
  marked.clear();
  function mark(r, style) {
    for (const label of labels.get(r.key) || []) {
      label.classList.add(style);
      marked.add(label);
    }
    const node = r.node;
    node.classList.add(style);
    marked.add(node);
  }
  for (const r of network) if (r.key !== k) mark(r, "traced");
  mark(record, "selected");
  selected = k;
  mode = filter;
  get("find").value = k;
  const info = get("details");
  info.replaceChildren(
    html("h2", record.tag),
    html("p", record.kind?.replaceAll("_", " ") || record.mode + " connection"),
  );
  if (record.issues) {
    for (const reason of record.issues) {
      const warning = html("p", reason);
      warning.className = "warning";
      info.append(warning);
    }
  }
  field("Object ID", record.id);
  if (record.owner)
    field("Mounted on", records.get(obj(record.owner))?.tag || record.owner);
  if (record.origin)
    field(
      "Artwork",
      record.origin === "schematic" ? "Approximate" : record.origin,
    );
  if (record.contacts) {
    for (const [port, uses] of Object.entries(record.contacts)) {
      if (!uses.length) field(port, "Unknown position");
      for (const use of uses)
        field(
          port + (use.line === null ? " · vacant" : ""),
          use.position.map((n) => +n.toFixed(2)).join(", "),
        );
    }
  } else {
    field(
      "From",
      records.get(obj(record.start)).tag + " · " + record.sourcePort,
    );
    field("To", records.get(obj(record.end)).tag + " · " + record.targetPort);
  }
  const box = bounds(k);
  field("Bounds", +box.width.toFixed(2) + " × " + +box.height.toFixed(2));
  for (const b of get("modes").children) {
    b.disabled = !!record.issues;
    b.setAttribute("aria-pressed", b.dataset.mode === mode);
  }
  const rows = network.filter((r) => r.mode);
  get("summary").textContent = record.issues
    ? "Excluded from all traces. Check the source before editing."
    : mode
      ? rows.length + " " + mode + " connections · undirected"
      : "Choose a network to follow its connections.";
  const links = get("links");
  links.replaceChildren();
  if (record.owner)
    links.append(
      button("Owner · " + records.get(obj(record.owner)).tag, () =>
        select(obj(record.owner)),
      ),
    );
  for (const id of mounts.get(record.id) || [])
    if (!record.mode)
      links.append(
        button("Mount · " + records.get(obj(id)).tag, () => select(obj(id))),
      );
  for (const issue of current.pending || []) {
    if (!record.mode && (record.id === issue.start || record.id === issue.end))
      links.append(
        button("Review · " + issue.id, () => select(line(issue.id))),
      );
  }
  const neighbours = mode
    ? network
    : [...(edges.get(k) || [])].map((id) => records.get(id));
  for (const n of neighbours)
    if (n.key !== k)
      links.append(button(n.tag + "  ·  " + n.id, () => select(n.key, mode)));
}
function apply(snapshot, rebuild = false) {
  const next = new Map(),
    index = new Map(),
    graph = new Map();
  const children = new Map(),
    anchored = new Map();
  let changes = 0;
  for (const [id, raw] of snapshot.groups) {
    if (next.has(id)) throw Error("Duplicate scene key");
    const prior = previous.get(id);
    if (!rebuild && prior?.raw === raw) next.set(id, prior);
    else {
      next.set(id, { raw, node: build(JSON.parse(raw)) });
      changes++;
    }
    const node = next.get(id).node;
    const anchor = node.dataset.anchorLine;
    if (anchor) {
      const k = line(anchor);
      if (!anchored.has(k)) anchored.set(k, []);
      anchored.get(k).push(node);
    }
  }
  function register(k, id, entry) {
    index.set(k, { ...entry, key: k, id, node: next.get(k).node });
    graph.set(k, new Set());
  }
  for (const [id, entry] of Object.entries(snapshot.objects)) {
    register(obj(id), id, entry);
    if (entry.owner) {
      if (!children.has(entry.owner)) children.set(entry.owner, []);
      children.get(entry.owner).push(id);
    }
  }
  for (const entry of snapshot.lines) {
    const k = line(entry.id);
    register(k, entry.id, entry);
    for (const dest of [obj(entry.start), obj(entry.end)]) {
      graph.get(k).add(dest);
      graph.get(dest).add(k);
    }
  }
  const pending = snapshot.pending || [];
  for (const entry of pending) {
    const k = line(entry.id);
    if (index.has(k) || !entry.issues?.length)
      throw Error("Invalid pending route");
    register(k, entry.id, entry);
  }
  const review = get("reviews");
  review.hidden = !pending.length;
  review.textContent = "Review routes (" + pending.length + ") →";
  review.onclick = () => {
    const i = pending.findIndex((r) => line(r.id) === selected);
    const k = line(pending[(i + 1) % pending.length].id);
    select(k);
    const box = bounds(k);
    const [, , w, h] = current.viewBox.split(" ").map(Number);
    const scale = Math.max(0.08, (1.5 * box.width) / w, (1.5 * box.height) / h);
    sheet.setAttribute(
      "viewBox",
      [
        box.x + (box.width - w * scale) / 2,
        box.y + (box.height - h * scale) / 2,
        w * scale,
        h * scale,
      ].join(" "),
    );
  };
  for (const [k, old] of previous) {
    if (next.get(k) !== old) old.node.remove();
    if (!next.has(k)) changes++;
  }
  let cursor = sheet.firstElementChild;
  for (const { node } of next.values()) {
    if (cursor !== node) sheet.insertBefore(node, cursor);
    else cursor = cursor.nextElementSibling;
  }
  if (snapshot.viewBox !== current?.viewBox)
    sheet.setAttribute("viewBox", snapshot.viewBox);
  sheet.setAttribute("stroke-width", snapshot.stroke);
  sheet.setAttribute("font-family", snapshot.fontFamily);
  previous = next;
  records = index;
  edges = graph;
  current = snapshot;
  mounts = children;
  labels = anchored;
  const find = get("find");
  let i = 0;
  for (const [k, r] of records) {
    const option = find.options[i++];
    const label = (r.issues ? "Review · " : "") + r.tag + " · " + r.id;
    if (!option) find.append(new Option(label, k));
    else if (option.value !== k || option.text !== label)
      option.replaceWith(new Option(label, k));
  }
  if (find.length > i) find.length = i;
  get("count").textContent =
    Object.keys(snapshot.objects).length +
    " objects · " +
    snapshot.lines.length +
    " connections";
  get("changes").textContent = changes + " groups refreshed";
  if (!records.has(selected)) {
    selected = records.has(obj(data.selected))
      ? obj(data.selected)
      : records.keys().next().value;
    mode = "";
  }
  if (selected) select(selected, mode);
  else {
    get("details").replaceChildren();
    get("links").replaceChildren();
    get("summary").textContent = "No objects";
  }
  return changes;
}
function revision(i, rebuild = false) {
  const result = apply(data.revisions[i][1], rebuild);
  [...get("versions").children].forEach((b, j) =>
    b.setAttribute("aria-pressed", j === i),
  );
  return result;
}
get("title").textContent = data.title;
data.revisions.forEach(([name], i) =>
  get("versions").append(button(name, () => revision(i))),
);
get("find").onchange = (e) => select(e.target.value);
for (const b of get("modes").children)
  b.onclick = () => {
    if (selected) select(selected, b.dataset.mode);
  };
let drag;
sheet.onpointerdown = (e) => {
  const v = sheet.viewBox.baseVal;
  drag = {
    x: e.clientX,
    y: e.clientY,
    left: v.x,
    top: v.y,
    scale: sheet.getScreenCTM().a,
    target: e.target.closest("[data-id],[data-owner]"),
  };
  sheet.setPointerCapture(e.pointerId);
};
sheet.onpointermove = (e) => {
  if (!drag) return;
  const dx = e.clientX - drag.x,
    dy = e.clientY - drag.y;
  if (Math.hypot(dx, dy) < 4 && !drag.panned) return;
  drag.panned = true;
  const v = sheet.viewBox.baseVal;
  v.x = drag.left - dx / drag.scale;
  v.y = drag.top - dy / drag.scale;
};
sheet.onpointercancel = () => {
  drag = null;
};
sheet.onpointerup = () => {
  const event = drag;
  drag = null;
  if (!event?.target || event.panned) return;
  const t = event.target.closest("[data-id]")?.dataset;
  if (t) select(key(t.id, t.type));
  else if (event.target.dataset.anchorLine)
    select(line(event.target.dataset.anchorLine));
  else {
    const owner = event.target.dataset.owner;
    const matches = current.lines
      .concat(current.pending || [])
      .filter((r) => r.group === owner);
    if (matches.length === 1) select(line(matches[0].id));
  }
};
function zoom(factor) {
  const v = sheet.viewBox.baseVal;
  const base = Number(current.viewBox.split(" ")[2]);
  if (v.width * factor < base / 32 || v.width * factor > base * 4) return;
  v.x += (v.width * (1 - factor)) / 2;
  v.y += (v.height * (1 - factor)) / 2;
  v.width *= factor;
  v.height *= factor;
}
get("fit").onclick = () => sheet.setAttribute("viewBox", current.viewBox);
get("plus").onclick = () => zoom(0.8);
get("minus").onclick = () => zoom(1.25);
revision(0);
window.semdio = {
  revision,
  update(snapshot) {
    const count = apply(snapshot);
    for (const b of get("versions").children)
      b.setAttribute("aria-pressed", "false");
    return count;
  },
  select: (id, type) => select(key(id, type)),
  bounds: (id, type) => bounds(key(id, type)),
  ports: (id) => structuredClone(records.get(obj(id))?.contacts),
  trace: (id, network, type) =>
    trace(key(id, type), network).map((r) => ({
      id: r.id,
      type: r.mode ? "connection" : "object",
    })),
};
