import { drawMap, LABELS, pips } from "./map.js";
import { BoardLibrary, LIBRARY_KEY, boardKey } from "./library.js";

const byId = (id) => document.getElementById(id);
const state = { board: null, busy: false, zoom: 0, request: 0 };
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
    gold: query.get("gold") ?? defaultGold, v: query.get("v") ?? version };
}

function boardURL(board) {
  const url = new URL(location.href);
  url.search = new URLSearchParams({
    players: board.players, board: board.seed, v: board.version,
    ...(board.version === 1 ? {} : { gold: board.gold }),
  }).toString();
  url.hash = "";
  return url;
}

function updateControls() {
  byId("new-board").disabled = state.busy;
  byId("new-label").textContent = state.busy ? "Drawing…" : "New board";
  choices.forEach((choice) => { choice.disabled = state.busy; });
  goldInput.disabled = state.busy;
  byId("previous").disabled = state.busy || !state.board || !library.previous(state.board);
  byId("save").disabled = state.busy || !state.board;
  const saved = Boolean(state.board && library.isSaved(state.board));
  byId("save").setAttribute("aria-pressed", String(saved));
  byId("save").title = saved ? "Remove from saved boards" : "Save to My boards";
  byId("save-label").textContent = saved ? "Saved" : "Save";
  byId("share").disabled = !state.board || state.busy;
  byId("print").disabled = !state.board || state.busy;
  byId("zoom-out").disabled = !state.board || !state.zoom;
  byId("zoom-in").disabled = !state.board || state.zoom === levels.length - 1;
  byId("zoom-reset").disabled = !state.board || !state.zoom;
  chart.setAttribute("aria-busy", String(state.busy));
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
  byId("gold-checklist-note").textContent = {
    2: "Use two gold tiles and one fewer 11 token than in the three-gold setup.",
    3: "Leave one gold tile in the box.",
    4: "Use all four gold tiles and one extra 11 token.",
  }[board.gold];
}

function showBoard(board) {
  drawMap(svg, board);
  byId("map-placeholder").hidden = true;
  svg.removeAttribute("hidden");
  byId("tile-info").textContent = "Tap a hex or harbor to inspect it.";
  countLabel.textContent = board.tiles.length + " hexes · " + new Set(
    board.tiles.filter((t) => t.island !== null).map((t) => t.island),
  ).size + " islands · " + board.gold + " gold";
  byId("legacy-board").hidden = board.version !== 1;
  paintInventory(board);

  const { opening, production } = board.balance;
  byId("opening-pct").textContent = opening.roll_percent;
  byId("opening-percent-suffix").hidden = false;
  byId("opening-resources").textContent = opening.low_resources + " of 5";
  for (const [resource, total] of Object.entries(production.pips)) {
    byId("pips-" + resource).value = total;
    byId("total-" + resource).textContent = total;
  }
  byId("production-caption").textContent = production.spread
    + "-pip gap from highest to lowest. Gold is separate.";
  byId("board-id").textContent = "Board " + board.seed + " · " + board.players + " players · " + board.gold + " gold";
  pickPlayers(board.players);
  pickGold(board.gold);
  status.textContent = board.players + "-player board ready with " + board.gold + " gold tiles. Opening roll coverage "
    + opening.roll_percent + " percent.";
}

function restoreChoices() {
  if (state.board) {
    pickPlayers(state.board.players);
    pickGold(state.board.gold);
  }
}

async function getBoard({ players, gold = defaultGold, seed = null, v = version, historyMode = "push" }) {
  const request = ++state.request;
  const replaced = seed === null ? state.board : null;
  state.busy = true;
  updateControls();
  if (!state.board) byId("map-placeholder").textContent = "Charting a new board…";
  errorBox.hidden = true;
  status.textContent = "Drawing a board.";

  try {
    const target = new URL(boardAPI, location.href);
    target.searchParams.set("players", players);
    target.searchParams.set("v", v);
    target.searchParams.set("gold", gold);
    if (seed !== null) target.searchParams.set("seed", seed);
    else if (state.board) target.searchParams.set("avoid", state.board.seed);
    const response = await fetch(target, { headers: { Accept: "application/json" }, cache: "no-store" });
    const data = await response.json().catch(() => null);
    if (request !== state.request) return;
    if (!response.ok || !data) {
      showError(data?.error ?? "The board could not be drawn. Try again.");
      restoreChoices();
      return;
    }
    showBoard(data);
    state.board = data;
    library.remember(data, replaced);
    if (libraryDialog.open) paintLibrary();
    if (historyMode !== "none") {
      const action = historyMode === "replace" ? "replaceState" : "pushState";
      history[action](null, "", boardURL(data));
    }
  } catch {
    if (request !== state.request) return;
    showError("Could not load a board. Check your connection and try New board.");
    restoreChoices();
  } finally {
    if (request === state.request) {
      state.busy = false;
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

byId("previous").addEventListener("click", () => openEntry(library.previous(state.board)));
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
    caption.textContent = board.players + " players · " + board.gold + " gold" + (board.version === 1 ? " · Original rules" : "");
    label.append(title, caption);
    const controls = document.createElement("div");
    controls.className = "library-item-controls";
    const isCurrent = boardKey(board) === boardKey(state.board);
    const open = libraryButton(isCurrent ? "Current" : "Open", () => {
      libraryDialog.close();
      openEntry(board);
    });
    open.disabled = isCurrent;
    if (!isCurrent) open.setAttribute("aria-label", "Open board " + board.seed);
    controls.append(open);
    if (saved) {
      const remove = libraryButton("Remove", () => {
        if (library.isSaved(board)) library.toggleSaved(board);
        paintLibrary();
        updateControls();
        libraryDialog.querySelector("form button").focus();
      });
      remove.setAttribute("aria-label", "Remove board " + board.seed + " from saved boards");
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
for (const button of layerControls) {
  button.addEventListener("click", () => {
    chart.dataset.layer = button.dataset.layer;
    for (const control of layerControls) control.setAttribute("aria-pressed", String(control === button));
  });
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

const link = fromURL();
if (["5", "6"].includes(link.players)) pickPlayers(link.players);
if (["2", "3", "4"].includes(link.gold)) pickGold(link.gold);
getBoard({ ...link, historyMode: "replace" });
