import { drawMap, LABELS, pips } from "./map.js";
import { BoardEditor, setupNotes } from "./editor.js";
import { OpeningFocus } from "./focus.js";
import { BoardLibrary, LIBRARY_KEY, boardKey, layoutTag } from "./library.js";

const byId = (id) => document.getElementById(id);
const state = { board: null, busy: false, rebalancing: false, zoom: 0, request: 0 };
const version = document.body.dataset.version;
const defaultGold = document.body.dataset.defaultGold;
const boardAPI = document.body.dataset.boardApi;
const chart = byId("chart");
const svg = byId("board-map");
const errorBox = byId("board-error");
const status = byId("board-status");
const dialog = byId("share-dialog");
const libraryDialog = byId("library-dialog");
const library = new BoardLibrary();
const choices = Array.from(document.querySelectorAll('input[name="players"]'));
const goldInput = byId("gold-count");
const levels = ["1", "1.3", "1.7", "2.3", "3"];
const countLabel = byId("map-meta");

function selectedPlayers() {
  return choices.find((choice) => choice.checked).value;
}

function pickPlayers(players) {
  for (const choice of choices) choice.checked = choice.value === String(players);
}

function pickGold(gold) {
  goldInput.value = String(gold);
  byId("gold-value").value = goldInput.value;
}

function fromURL() {
  const query = new URLSearchParams(location.search);
  return { players: query.get("players") ?? "6", seed: query.get("board"),
    gold: query.get("gold") ?? defaultGold, v: query.get("v") ?? version,
    layout: query.get("layout") ?? "", layout_off: query.get("layout_off") === "1",
    edits: query.get("edits") ?? "", priorities: query.get("priorities") ?? "",
    comparison: query.get("comparison") ?? "" };
}

function boardURL(board) {
  const url = new URL(location.href);
  url.search = new URLSearchParams({
    players: board.players, board: board.seed, v: board.version,
    ...(board.version === 1 ? {} : { gold: board.gold }),
    ...(board.layout ? { layout: board.layout } : {}),
    ...(board.layout_off ? { layout_off: "1" } : {}),
    ...(board.edits ? { edits: board.edits } : {}),
    ...(board.priorities ? { priorities: board.priorities } : {}),
    ...(board.comparison ? { comparison: board.comparison } : {}),
  }).toString();
  url.hash = "";
  return url;
}

function updateControls() {
  const busy = state.busy || Boolean(editor.pending);
  byId("new-board").disabled = busy;
  byId("new-label").textContent = state.busy && !state.rebalancing ? "Drawing…" : "New board";
  choices.forEach((choice) => { choice.disabled = busy; });
  goldInput.disabled = busy;
  byId("previous").disabled = busy || !state.board || !previousBoard();
  byId("save").disabled = busy || !state.board;
  const saved = Boolean(state.board && library.isSaved(state.board));
  byId("save").setAttribute("aria-pressed", String(saved));
  byId("save").title = saved ? "Remove from saved boards" : "Save to My boards";
  byId("save-label").textContent = saved ? "Saved" : "Save";
  byId("share").disabled = !state.board || busy;
  byId("print").disabled = !state.board || busy;
  byId("edit-board").disabled = !state.board || busy;
  byId("zoom-out").disabled = !state.board || !state.zoom;
  byId("zoom-in").disabled = !state.board || state.zoom === levels.length - 1;
  byId("zoom-reset").disabled = !state.board || !state.zoom;
  chart.setAttribute("aria-busy", String(state.busy));
  focusControls.setBusy(busy || !state.board, state.rebalancing);
}

function showError(message) {
  errorBox.textContent = message;
  errorBox.hidden = false;
  if (!state.board) byId("map-placeholder").textContent = "No board yet. Choose New board to try again.";
}

function paintInventory(board) {
  const terrain = Object.create(null);
  const numbers = Object.create(null);
  let tokenCount = 0;
  for (const tile of board.tiles) {
    terrain[tile.terrain] = (terrain[tile.terrain] ?? 0) + 1;
    if (tile.number !== null) {
      numbers[tile.number] = (numbers[tile.number] ?? 0) + 1;
      tokenCount++;
    }
  }
  for (const label of document.querySelectorAll("[data-quantity]")) {
    label.textContent = terrain[label.dataset.quantity] ?? 0;
  }
  for (const label of document.querySelectorAll("[data-token-value]")) {
    label.textContent = "×" + (numbers[label.dataset.tokenValue] ?? 0);
  }
  byId("number-total").textContent = tokenCount;
  byId("harbor-total").textContent = board.harbors.filter((port) => port.x !== null).length;
  byId("generic-harbor-total").textContent = board.harbors.filter((port) => port.kind === "generic").length;
  byId("gold-checklist-note").textContent = {
    2: "Use two gold tiles and one fewer 11 token than in the three-gold setup.",
    3: "Leave one gold tile in the box.",
    4: "Use all four gold tiles and one extra 11 token.",
  }[board.gold];
}

function paintBalance({ opening, main_production: main, production }) {
  byId("opening-pct").textContent = opening.roll_percent;
  byId("opening-percent-suffix").hidden = false;
  byId("opening-resources").textContent = opening.low_resources + " of 5";
  for (const [scope, result] of [["main", main], ["whole", production]]) {
    const gauge = byId(scope + "-gap");
    gauge.value = result.spread;
    gauge.setAttribute("aria-valuetext", result.spread + " pip gap");
    gauge.hidden = false;
    byId(scope + "-gap-value").textContent = result.spread;
  }
  for (const [resource, total] of Object.entries(production.pips)) {
    byId("main-total-" + resource).textContent = main.pips[resource];
    byId("pips-" + resource).value = total;
    byId("total-" + resource).textContent = total;
  }
}

function showBoard(board) {
  drawMap(svg, board);
  byId("map-placeholder").hidden = true;
  svg.removeAttribute("hidden");
  byId("tile-info").textContent = "Tap a hex or harbor to inspect it.";
  const islands = board.island_count ?? new Set(
    board.tiles.filter((t) => t.island !== null).map((t) => t.island),
  ).size;
  countLabel.textContent = board.tiles.length + " hexes · " + islands + " islands · " + board.gold + " gold";
  byId("legacy-board").hidden = board.version >= Number(version);
  paintInventory(board);
  paintBalance(board.balance);
  focusControls.paintBoard(board);
  const warnings = setupNotes(board);
  byId("setup-warnings").hidden = !warnings.length;
  byId("setup-warning-title").textContent = "Setup warnings (" + warnings.length + ")";
  byId("setup-warning-list").replaceChildren(...warnings.map((note) => {
    const li = document.createElement("li");
    li.textContent = note;
    return li;
  }));

  byId("board-id").textContent = "Board " + board.seed + " · " + board.players + " players · " + board.gold + " gold"
    + (layoutTag(board) ? " · " + layoutTag(board) : "") + (board.at_original ? " · Original layout" : "");
  pickPlayers(board.players);
  pickGold(board.gold);
  status.textContent = board.players + "-player board ready with " + board.gold + " gold tiles. Opening roll coverage "
    + board.balance.opening.roll_percent + " percent.";
}

function restoreChoices() {
  if (state.board) {
    pickPlayers(state.board.players);
    pickGold(state.board.gold);
  }
}

function apiURL({ players, gold, seed, v, layout, layout_off: layoutOff, edits, priorities, comparison }) {
  const target = new URL(boardAPI, location.href);
  target.searchParams.set("players", players);
  target.searchParams.set("gold", gold);
  target.searchParams.set("v", v);
  if (seed !== null) target.searchParams.set("seed", seed);
  if (layout) target.searchParams.set("layout", layout);
  if (layoutOff) target.searchParams.set("layout_off", "1");
  if (edits) target.searchParams.set("edits", edits);
  if (priorities) target.searchParams.set("priorities", priorities);
  if (comparison) target.searchParams.set("comparison", comparison);
  return target;
}

async function getBoard({ players, gold = defaultGold, seed = null, v = version, layout = "", layout_off = false,
                          edits = "", priorities = "", comparison = "", historyMode = "push", focus = null }) {
  if (editor.active) closeEditor();
  const request = ++state.request;
  const rebalancing = focus !== null;
  const replaced = seed === null || rebalancing ? state.board : null;
  state.busy = true;
  state.rebalancing = rebalancing;
  updateControls();
  if (!state.board) byId("map-placeholder").textContent = "Charting a new board…";
  errorBox.hidden = true;
  status.textContent = rebalancing ? "Rebalancing starting resources." : "Drawing a board.";
  if (rebalancing) focusControls.feedback("Rearranging the main island…");

  try {
    const target = apiURL({ players, gold, seed, v, layout, layout_off, edits, priorities, comparison });
    if (seed === null && state.board) target.searchParams.set("avoid", state.board.seed);
    if (rebalancing) target.searchParams.set("focus", focus);
    const response = await fetch(target, { headers: { Accept: "application/json" }, cache: "no-store" });
    const data = await response.json().catch(() => null);
    if (request !== state.request) return;
    if (!response.ok || !data) {
      if (rebalancing) focusControls.feedback(data?.error ?? "Could not rebalance the main island. Try again.", true);
      else showError(data?.error ?? "The board could not be drawn. Try again.");
      restoreChoices();
      return;
    }
    showBoard(data);
    state.board = data;
    if (rebalancing) {
      focusControls.feedback("Main island rebalanced. Use Edit history to undo this change.");
    }
    editor.renderHistory();
    library.remember(data, replaced);
    if (libraryDialog.open) paintLibrary();
    if (historyMode !== "none") {
      const action = historyMode === "replace" ? "replaceState" : "pushState";
      history[action](null, "", boardURL(data));
    }
  } catch {
    if (request !== state.request) return;
    if (rebalancing) focusControls.feedback("Could not rebalance the main island. Try again.", true);
    else showError("Could not load a board. Check your connection and try New board.");
    restoreChoices();
  } finally {
    if (request === state.request) {
      state.busy = false;
      state.rebalancing = false;
      updateControls();
    }
  }
}

function newBoard() {
  getBoard({ players: selectedPlayers(), gold: goldInput.value });
}

byId("new-board").addEventListener("click", newBoard);
for (const choice of choices) {
  choice.addEventListener("change", newBoard);
}
goldInput.addEventListener("input", () => { byId("gold-value").value = goldInput.value; });
goldInput.addEventListener("change", newBoard);
window.addEventListener("popstate", () => getBoard({ ...fromURL(), historyMode: "none" }));

function openEntry(entry) {
  if (!entry) return;
  getBoard({ ...entry, v: entry.version });
}

function previousBoard() {
  if (editor.active && boardKey(editor.initial) !== boardKey(state.board)) return editor.initial;
  return library.previous(state.board);
}

byId("previous").addEventListener("click", () => openEntry(previousBoard()));
byId("save").addEventListener("click", () => {
  const saved = library.toggleSaved(state.board);
  updateControls();
  status.textContent = saved
    ? (library.persistent ? "Saved to My boards." : "Saved in this tab only. Use Share to keep the board.")
    : "Removed from saved boards.";
});

function libraryButton(text, action) {
  const button = document.createElement("button");
  button.textContent = text;
  button.type = "button";
  button.className = "button quiet";
  button.addEventListener("click", action);
  return button;
}

function renderShelf(id, entries, saved) {
  const items = entries.map((board) => {
    const li = document.createElement("li");
    const label = document.createElement("div");
    const title = document.createElement("span");
    title.className = "library-item-title";
    title.textContent = "Board " + board.seed;
    const caption = document.createElement("span");
    caption.className = "library-item-caption";
    const history = layoutTag(board);
    const badge = history || (board.priorities ? "Opening priorities" : board.version === 1 ? "Original rules" : "");
    caption.textContent = board.players + " players · " + board.gold + " gold" + (badge ? " · " + badge : "");
    label.append(title, caption);
    const controls = document.createElement("div");
    controls.className = "library-item-controls";
    const isCurrent = boardKey(board) === boardKey(state.board);
    const open = libraryButton(isCurrent ? "Current" : "Open", () => {
      libraryDialog.close();
      openEntry(board);
    });
    open.disabled = isCurrent;
    const variant = history ? " (" + history + ")" : "";
    if (!isCurrent) open.setAttribute("aria-label", "Open board " + board.seed + variant);
    controls.append(open);
    if (saved) {
      const remove = libraryButton("Remove", () => {
        if (library.isSaved(board)) library.toggleSaved(board);
        paintLibrary();
        updateControls();
        libraryDialog.querySelector("form button").focus();
      });
      remove.setAttribute("aria-label", "Remove board " + board.seed + variant + " from saved boards");
      controls.append(remove);
    }
    li.append(label, controls);
    return li;
  });
  byId(id + "-boards").replaceChildren(...items);
  byId(id + "-empty").hidden = items.length > 0;
}

function paintLibrary() {
  byId("library-scope").textContent = library.persistent
    ? "Saved and recent boards are kept in this browser. Use Share to keep a link elsewhere."
    : "Browser storage is unavailable. These boards are remembered only in this tab.";
  renderShelf("saved", library.saved, true);
  renderShelf("recent", library.recent, false);
}

byId("my-boards").addEventListener("click", () => {
  library.reload();
  paintLibrary();
  libraryDialog.showModal();
});
window.addEventListener("storage", (event) => {
  if (event.key !== LIBRARY_KEY && event.key !== null) return;
  library.reload();
  updateControls();
  if (libraryDialog.open) paintLibrary();
});

const layerControls = document.querySelectorAll(".layer");
function setLayer(layer) {
  chart.dataset.layer = layer;
  for (const control of layerControls) control.setAttribute("aria-pressed", String(control.dataset.layer === layer));
}
for (const button of layerControls) {
  button.addEventListener("click", () => setLayer(button.dataset.layer));
}
byId("coordinates").addEventListener("change", (event) => {
  chart.dataset.coordinates = String(event.target.checked);
});

function setZoom(index) {
  if (index < 0 || index >= levels.length || !state.board) return;
  const canvas = byId("map-canvas");
  const cx = (chart.scrollLeft + chart.clientWidth / 2) / canvas.offsetWidth;
  const cy = (chart.scrollTop + chart.clientHeight / 2) / canvas.offsetHeight;
  state.zoom = index;
  chart.dataset.zoom = levels[index];
  chart.scrollLeft = cx * canvas.offsetWidth - chart.clientWidth / 2;
  chart.scrollTop = cy * canvas.offsetHeight - chart.clientHeight / 2;
  updateControls();
}

byId("zoom-out").addEventListener("click", () => setZoom(state.zoom - 1));
byId("zoom-in").addEventListener("click", () => setZoom(state.zoom + 1));
byId("zoom-reset").addEventListener("click", () => setZoom(0));

svg.addEventListener("click", (event) => {
  if (!state.board) return;
  svg.querySelector(".selected")?.classList.remove("selected");
  if (editor.active) {
    editor.onMapClick(event);
    return;
  }
  const port = event.target.closest("[data-port]");
  if (port) {
    byId("tile-info").textContent = port.dataset.port;
    return;
  }
  const cell = event.target.closest("[data-cell]");
  if (!cell) return;
  const tile = state.board.tiles.find((item) => item.location === cell.dataset.cell);
  if (!tile) return;
  cell.classList.add("selected");
  const details = [tile.location, LABELS[tile.terrain]];
  if (tile.number !== null) {
    const count = pips(tile.number);
    details.push("roll " + tile.number + " (" + count + (count === 1 ? " pip)" : " pips)"));
    details.push(tile.island === 0 ? "central starting island" : "outer island " + tile.island);
  }
  byId("tile-info").textContent = details.join(" · ");
});

byId("share").addEventListener("click", () => {
  if (!state.board) return;
  byId("share-url").value = boardURL(state.board).href;
  byId("share-feedback").textContent = "";
  dialog.showModal();
  byId("share-url").focus();
  byId("share-url").select();
});
byId("copy-link").addEventListener("click", async () => {
  const input = byId("share-url");
  try {
    await navigator.clipboard.writeText(input.value);
    byId("share-feedback").textContent = "Copied";
  } catch {
    input.focus();
    input.select();
    byId("share-feedback").textContent = "Link selected. Copy it to share.";
  }
});
byId("print").addEventListener("click", () => window.print());

async function requestEdit(board, command, signal) {
  const target = apiURL({ ...board, v: board.version });
  for (const [key, value] of Object.entries(command)) target.searchParams.set(key, value);
  let response;
  try {
    response = await fetch(target, { headers: { Accept: "application/json" }, cache: "no-store", signal });
  } catch {
    throw new Error("Could not apply that edit. Your board is unchanged. Try again.");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok || !data?.tiles) {
    throw new Error(data?.error ?? "Could not apply that edit. Your board is unchanged.");
  }
  return data;
}

let setupLayer = "all";
const editor = new BoardEditor({
  map: svg, chart, getBoard: () => state.board, submit: requestEdit,
  apply(board) {
    state.board = board;
    showBoard(board);
    history.replaceState(null, "", boardURL(board));
  },
  start: beginEditor,
  done: () => closeEditor(true),
  update: updateControls,
});

function closeEditor(returnFocus = false) {
  if (!editor.active) return;
  const initial = editor.close();
  if (boardKey(state.board) !== boardKey(initial)) library.remember(state.board, initial);
  setLayer(setupLayer);
  if (libraryDialog.open) paintLibrary();
  updateControls();
  if (returnFocus) byId("edit-board").focus();
}

function beginEditor() {
  if (editor.active || state.busy || !state.board) return;
  setupLayer = chart.dataset.layer;
  setLayer("all");
  svg.querySelector(".selected")?.classList.remove("selected");
  editor.open(state.board);
}

byId("edit-board").addEventListener("click", () => {
  if (editor.active) closeEditor(true);
  else beginEditor();
});

const focusControls = new OpeningFocus((focus) => {
  if (state.board && !state.busy && !editor.pending) {
    getBoard({ ...state.board, v: state.board.version, focus });
  }
});

const link = fromURL();
if (["5", "6"].includes(link.players)) pickPlayers(link.players);
if (["2", "3", "4"].includes(link.gold)) pickGold(link.gold);
getBoard({ ...link, historyMode: "replace" });
