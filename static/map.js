const SVG_NS = "http://www.w3.org/2000/svg";
const RADIUS = 32;
const COLUMN = Math.sqrt(3) * RADIUS / 2;
const ROW = RADIUS * 1.5;
const CORNERS = [[0, -RADIUS], [COLUMN, -RADIUS / 2], [COLUMN, RADIUS / 2],
  [0, RADIUS], [-COLUMN, RADIUS / 2], [-COLUMN, -RADIUS / 2]];
const EDGE_STEPS = [[1, -1], [2, 0], [1, 1], [-1, 1], [-2, 0], [-1, -1]];
const EDGE_NAMES = ["northeast", "east", "southeast", "southwest", "west", "northwest"];
const HEX = CORNERS.map(([x, y]) => [x.toFixed(3), y].join(",")).join(" ");

export const LABELS = {
  wood: "Lumber", brick: "Brick", sheep: "Wool", grain: "Grain", ore: "Ore", gold: "Gold", sea: "Sea",
};
const PORT_CODE = { wood: "L", brick: "B", sheep: "W", grain: "G", ore: "O" };
const TONES = {
  wood: ["#729878", "#385f4b"],
  brick: ["#c78b64", "#99513d"],
  sheep: ["#abbf70", "#7b9b59"],
  grain: ["#e2c169", "#ad7b32"],
  ore: ["#a2adb2", "#627180"],
  gold: ["#dead63", "#956140"],
};
const WATER = ["#24545f", "#285965", "#24525c", "#2b5c67"];

// Original vector terrain illustrations. The artwork sits under the number disc.
const TERRAIN_ART = {
  wood: '<path fill="#527b5c" d="M-33 6-24-9l8 4 6-13L2-5l12-8 15 11 5 21h-67Z"/><path fill="#345b48" d="m-23 5-10 15h20l-7-10h6l-10-17-9 17h6ZM18 3 9 19h19l-7-10h4L17-6 9 9h6Zm-4 13-7 11h14Z"/><path fill="#315743" d="m-11 6-6 11h4l-6 9h16l-6-9h4Zm34-21-7 11h14Z"/><path stroke="#a8b983" opacity=".65" stroke-width="1" d="m-19-19 3-5 3 5m27-1 2-4 2 4M-14 24l7 1m16-2 6-2"/>',
  brick: '<path fill="#b97450" d="M-34-6q13-11 28-6L19-24l15 18v30h-68Z"/><path fill="#99523c" d="M-35 10Q-22 1-9 3 4 4 14-4 24-10 35-7v39h-70Z"/><path fill="none" stroke="#e7a479" stroke-width="1.3" d="M-28 11h12l5-4m23-7h13l4-3M-29 17h15l5-3m17 3h12l7-4M-16 22h9m9 2h11m-35-37 7-3m28-4 6-2 7 5"/>',
  sheep: '<path fill="#95ad65" d="M-34 5Q-14-11 4-9 18-8 35 3v30h-69Z"/><path fill="#739258" d="M-36 17Q-18 8 0 12q18 4 36-1v25h-72Z"/><g fill="#f1e8c4"><circle cx="-17" cy="12" r="3.3"/><circle cx="-22" cy="13" r="3.1"/><circle cx="18" cy="20" r="3.4"/><circle cx="23" cy="19" r="3.3"/><circle cx="18" cy="-11" r="2.7"/><circle cx="22" cy="-10" r="2.5"/></g><path stroke="#405b40" stroke-width="1.6" d="M-23 15v3m5-3v3m35 4v3m5-3v3m-2-32v2"/>',
  grain: '<path fill="#bb9446" d="M-33-3 30-15l4 44h-68Z"/><path fill="#d6b158" d="m-32 13 59-18 5 10-59 25-6-6Zm20-40 25 8-50 15-2-9Z"/><path fill="none" stroke="#f3da8d" stroke-width="1.5" d="m-31 19 22-7m-16 17 27-12m2 15 24-13M15 2l16-6m-57-5 16-6m18-3 15-4"/>',
  ore: '<path fill="#6f7c88" d="m-36 15 16-29 9 8 11-18L18 2l7-12 12 22v22h-73Z"/><path fill="#586674" d="m3-19 15 21 7-12 12 22v22H-4l9-17-6-14 4-9Z"/><path fill="#d9ded8" d="m-20-14 9 8-3 5-5-7-4 2-3 5-3 1Zm20-10L11-9 2-14l-4 4-6 1Zm25 14 8 15-8-6-5 1Z"/><path stroke="#a5aeb4" fill="none" d="m-29 16 8-6m-1 14 6-8m29 8 4-8 10-4"/>',
  gold: '<path fill="#9f6c42" d="m-35 7 15-14 13 1 11-14L33-4l3 40h-71Z"/><path fill="#c08c51" d="m-34 19 15-10 10 4 8-9 15 3 14-10 7 20v13h-70Z"/><path fill="#ffdc81" d="m15-13 4 5-4 5-4-5Zm8 7 3 4-3 4-3-4Zm-43 17 4 5-4 6-4-6Zm7 8 3 4-3 4-3-4Zm25-2 4 3-4 5-4-5Z"/><path fill="none" stroke="#e7b775" d="m-30-1 9-7 6-2m22-10 5 1 12 6m7 17-6 6-8 3"/>',
};

function svgEl(name, attrs = {}, content) {
  const el = document.createElementNS(SVG_NS, name);
  for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
  if (content !== undefined) el.textContent = content;
  return el;
}

const translate = (x, y) => "translate(" + x + " " + y + ")";
const key = (x, y) => x + "," + y;
export const pips = (number) => 6 - Math.abs(7 - number);

function makeDefs() {
  const defs = svgEl("defs");
  const clip = svgEl("clipPath", { id: "tile-clip" });
  clip.append(svgEl("polygon", { points: HEX }));
  defs.append(clip);
  for (const [terrain, [light, dark]] of Object.entries(TONES)) {
    const color = svgEl("linearGradient", { id: "tone-" + terrain, x2: ".2", y2: "1" });
    color.append(svgEl("stop", { "stop-color": light, offset: "0" }),
      svgEl("stop", { "stop-color": dark, offset: "1" }));
    const art = svgEl("g", { id: "art-" + terrain, "clip-path": "url(#tile-clip)" });
    art.innerHTML = TERRAIN_ART[terrain];
    defs.append(color, art);
  }
  return defs;
}

function makeToken(number) {
  const count = pips(number);
  const token = svgEl("g", { class: "tile-token" + (count === 5 ? " is-hot" : "") });
  token.append(
    svgEl("ellipse", { cy: "2.1", rx: "16.5", ry: "16.2", fill: "#161f20", opacity: ".42" }),
    svgEl("circle", { r: "16", class: "disc-ring" }),
    svgEl("circle", { r: "13.9", class: "disc-face" }),
    svgEl("text", { x: "0", y: "4.6", class: "tile-number" }, number),
  );
  for (let j = 0; j < count; j++) {
    token.append(svgEl("circle", { cx: (j - (count - 1) / 2) * 3.2, cy: "8.9", r: "1.08", class: "pip-dot" }));
  }
  return token;
}

function makeTile(tile) {
  const { x, y, terrain, number } = tile;
  const land = terrain !== "sea";
  const group = svgEl("g", {
    id: "cell-" + tile.location, "data-cell": tile.location, "data-island": tile.island ?? "",
    transform: translate(x * COLUMN, y * ROW),
    class: land ? "land-cell" : "water-cell",
  });
  group.append(svgEl("title", {}, tile.location + " · " + LABELS[terrain] + (land ? " · " + number : "")));
  if (land) {
    group.append(svgEl("polygon", { points: HEX, fill: "url(#tone-" + terrain + ")", class: "tile-ground" }),
      svgEl("use", { href: "#art-" + terrain, class: "tile-art" }),
      svgEl("polygon", { points: HEX, fill: "none", class: "land-hex" }),
      makeToken(number));
  } else {
    group.append(
      svgEl("polygon", { points: HEX, class: "sea-hex", fill: WATER[(y * 3 + x) % WATER.length],
        stroke: "#1a4450", "stroke-width": "1" }),
      svgEl("path", { d: "M-17 1q4-3 8 0t8 0m6 4q4-3 8 0t8 0m-21-11q4-3 8 0t8 0", stroke: "#86acaa",
        "stroke-width": ".8", opacity: ".55", fill: "none", "pointer-events": "none" }),
    );
  }
  group.append(svgEl("text", { x: "0", y: "24.5", class: "tile-coordinate" }, tile.location));
  return group;
}

function makeMainBorder(tiles, cells) {
  const outline = svgEl("path", { class: "main-border", fill: "none", stroke: "#ffe3a1",
    "stroke-width": "2.1", "stroke-linecap": "round", opacity: ".93" });
  const paths = [];
  for (const tile of tiles) {
    if (tile.island !== 0) continue;
    for (let edge = 0; edge < 6; edge++) {
      const [dx, dy] = EDGE_STEPS[edge];
      if (cells.get(key(tile.x + dx, tile.y + dy))?.island === 0) continue;
      const [[ax, ay], [bx, by]] = [CORNERS[edge], CORNERS[(edge + 1) % 6]];
      const x = tile.x * COLUMN;
      const y = tile.y * ROW;
      paths.push([x + ax, y + ay, x + bx, y + by].reduce(
        (path, value, i) => path + ["M", " ", "L", " "][i] + value.toFixed(2), ""));
    }
  }
  outline.setAttribute("d", paths.join(" "));
  return outline;
}

export function harborName(port) {
  return port.kind === "generic" ? "3:1 general harbor" : "2:1 " + LABELS[port.kind].toLowerCase() + " harbor";
}

const waterKey = (x, y, edge) => key(x + EDGE_STEPS[edge][0], y + EDGE_STEPS[edge][1]);

export function coastalEdges(board, portIndex) {
  const water = new Set(board.tiles.filter((tile) => tile.island === null).map((tile) => key(tile.x, tile.y)));
  const occupied = new Map(board.harbors.flatMap((port, i) =>
    port.x === null ? [] : [[waterKey(port.x, port.y, port.edge), i]]));
  const port = board.harbors[portIndex];
  return board.tiles.flatMap((tile) => {
    if (tile.island === null) return [];
    return EDGE_NAMES.flatMap((direction, edge) => {
      if (port.x === tile.x && port.y === tile.y && port.edge === edge) return [];
      const sea = waterKey(tile.x, tile.y, edge);
      if (!water.has(sea)) return [];
      const other = occupied.get(sea);
      const swap = other !== undefined && other !== portIndex ? board.harbors[other] : null;
      const action = port.x === null ? "replace " : "swap with ";
      const label = tile.location + " " + direction + " edge" + (swap ? " (" + action + harborName(swap) + ")" : "");
      return [{ tile, edge, label }];
    });
  });
}

export function drawHarborTargets(svg, edges) {
  const layer = svg.querySelector("#harbor-targets");
  layer.replaceChildren(...edges.map(({ tile, edge, label }) => {
    const [a, b] = [CORNERS[edge], CORNERS[(edge + 1) % 6]];
    const x = tile.x * COLUMN + (a[0] + b[0]) * .44;
    const y = tile.y * ROW + (a[1] + b[1]) * .44;
    const handle = svgEl("g", { class: "harbor-target", transform: translate(x, y),
      "data-harbor-target": tile.location + "," + edge });
    handle.append(svgEl("title", {}, label), svgEl("circle", { r: "8", class: "target-hit" }),
      svgEl("circle", { r: "3.7", class: "target-dot" }));
    return handle;
  }));
}

function makeHarbor(port, cells, index) {
  const { x, y, kind, edge } = port;
  const [a, b] = [CORNERS[edge], CORNERS[(edge + 1) % 6]];
  const [mx, my] = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
  const norm = Math.hypot(mx, my);
  const [bx, by] = [mx + 13 * mx / norm, my + 13 * my / norm];
  const width = kind === "generic" ? 23 : 34;
  const coast = cells.get(key(x, y)).location;
  const label = harborName(port);
  const group = svgEl("g", { "data-port": coast + " · " + label, "data-port-index": index,
    transform: translate(x * COLUMN, y * ROW), class: "harbor" });
  group.append(svgEl("title", {}, coast + " · " + label));
  for (const [vx, vy] of [a, b]) {
    group.append(svgEl("line", { x1: vx * .96, y1: vy * .96, x2: bx, y2: by,
      stroke: "#f7ddb0", "stroke-width": "1.7", "stroke-linecap": "round" }));
    group.append(svgEl("circle", { cx: vx * .96, cy: vy * .96, r: "2.15",
      fill: "#fcdeb0", stroke: "#25444a", "stroke-width": ".7" }));
  }
  group.append(
    svgEl("rect", { x: bx - width / 2, y: by - 6.9, width, height: "13.8", rx: "4", class: "harbor-badge" }),
    svgEl("text", { x: bx, y: by, class: kind === "generic" ? "port-label-generic" : "" },
      kind === "generic" ? "3:1" : "2:1 " + PORT_CODE[kind]),
  );
  return group;
}

function makeChartMarks() {
  const marks = svgEl("g", { class: "chart-detail", transform: translate(37, 37), "aria-hidden": "true" });
  marks.append(svgEl("circle", { r: "14.5", fill: "none", "stroke-width": ".8", stroke: "#688c87" }),
    svgEl("path", { d: "M0-10 5 6 0 3-5 6Z", fill: "#e4c585" }),
    svgEl("path", { d: "M-12 0h5m14 0h5M0 9v3", fill: "none", stroke: "#9eb1a0" }),
    svgEl("text", { x: "-3.5", y: "-19", class: "chart-label" }, "N"));
  return marks;
}

export function drawMap(svg, board) {
  const tiles = board.tiles;
  const cells = new Map(tiles.map((tile) => [key(tile.x, tile.y), tile]));
  const viewPad = 42;
  svg.setAttribute("viewBox", [-viewPad, -viewPad, 18 * COLUMN + 2 * viewPad, 8 * ROW + 2 * viewPad].join(" "));
  svg.replaceChildren(
    svgEl("title", { id: "map-svg-title" }, "Seafarers board for " + board.players + " players"),
    svgEl("desc", { id: "map-svg-desc" }, "Nine rows of terrain, sea, number tokens and coastal harbors. The central island is outlined in gold."),
    makeDefs(),
    makeChartMarks(),
    ...tiles.map(makeTile),
    makeMainBorder(tiles, cells),
    svgEl("g", { id: "harbor-targets", "aria-hidden": "true" }),
    ...board.harbors.flatMap((port, index) => port.x === null ? [] : [makeHarbor(port, cells, index)]),
  );
}
