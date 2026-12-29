import { coastalEdges, drawHarborTargets, harborName } from "./map.js";

const byId = (id) => document.getElementById(id);
export const setupNotes = (board) => [
  ...(board?.placement_notes ?? []), ...(board?.balance_notes ?? []), ...(board?.focus_notes ?? []),
];

function deltaChip(label, amount, unit, higherIsBetter) {
  const chip = document.createElement("li");
  if (!amount) {
    chip.textContent = label + " unchanged";
  } else {
    chip.textContent = label + " " + (amount > 0 ? "+" : "−") + Math.abs(amount) + " "
      + (Math.abs(amount) === 1 ? unit.replace(/s$/, "") : unit);
    chip.dataset.tone = (amount > 0) === higherIsBetter ? "up" : "down";
  }
  return chip;
}

export class BoardEditor {
  initial = null;
  mode = "terrain";
  selected = null;
  selectedPort = null;
  focusCell = null;
  pending = null;
  comparison = null;
  feedback = null;
  historyView = null;

  constructor({ map, chart, getBoard, submit, apply, start, done, update }) {
    Object.assign(this, { map, chart, getBoard, submit, apply, start, done, update });
    this.modeButtons = Array.from(document.querySelectorAll(".editor-mode"));
    this.modeButtons.forEach((button) => {
      button.addEventListener("click", () => {
        if (this.mode === button.dataset.kind) return;
        this.mode = button.dataset.kind;
        this.clearSelection();
        this.feedback = null;
        this.render();
      });
    });
    byId("finish-edit").addEventListener("click", () => this.done());
    byId("undo-swap").addEventListener("click", () => {
      const latest = this.history.findLast((change) => change.active);
      if (latest) this.toggle(latest);
    });
    byId("reset-edits").addEventListener("click", () => {
      if (!this.active) this.start();
      this.perform({ reset: "1" }, () => "Original layout restored. You can still restore individual edits.");
    });
    byId("harbor-choice").addEventListener("change", (event) => {
      this.selectedPort = event.target.value === "" ? null : Number(event.target.value);
      byId("harbor-destination").value = "";
      this.feedback = null;
      this.render();
    });
    byId("harbor-destination").addEventListener("change", (event) => {
      byId("move-harbor").disabled = Boolean(this.pending) || !event.target.value;
    });
    byId("harbor-editor").addEventListener("submit", (event) => {
      event.preventDefault();
      if (byId("harbor-destination").value) this.movePort(byId("harbor-destination").value);
    });
    this.map.addEventListener("keydown", (event) => this.onKey(event));
    this.map.addEventListener("focusin", (event) => {
      if (!this.active || this.mode === "harbors" || !event.target.dataset.cell) return;
      this.focusCell = event.target.dataset.cell;
      this.syncMap();
    });
  }

  get active() { return this.initial !== null; }
  get history() { return this.getBoard()?.edit_history ?? []; }

  clearSelection() {
    this.selected = this.selectedPort = null;
    byId("harbor-destination").value = "";
  }

  open(board) {
    this.initial = board;
    this.mode = "terrain";
    this.focusCell = null;
    if (board.original_balance) {
      this.comparison = { against: board.original_balance, priorNotes: [], caption: "Compared with the generated board" };
    }
    this.render();
    this.modeButtons[0].focus();
  }

  close() {
    const initial = this.initial;
    this.pending?.abort();
    this.pending = this.initial = this.comparison = this.feedback = null;
    this.clearSelection();
    this.render();
    return initial;
  }

  error(text) {
    this.feedback = { error: true, text };
    this.render();
  }

  select(tile) {
    if (!this.active || this.pending || this.mode === "harbors") return;
    const relocating = this.mode === "islands";
    if (relocating && (tile.island === 0 || (tile.island === null && !this.selected))) {
      this.error("Pick an outer-island tile first, then a sea hex.");
      return;
    }
    if (!relocating && tile.island === null) {
      this.error("Pick two land hexes to swap.");
      return;
    }
    this.focusCell = tile.location;
    this.feedback = null;
    if (!this.selected || this.selected === tile || (relocating && tile.island !== null)) {
      this.selected = this.selected === tile ? null : tile;
      this.render();
      return;
    }
    const pair = this.selected.location + "," + tile.location;
    this.perform(relocating ? { relocate: pair } : { swap: this.mode + "," + pair },
      (board) => board.edit_history.at(-1).label);
  }

  movePort(destination) {
    if (this.selectedPort === null) return;
    this.perform({ harbor: this.selectedPort + "," + destination }, (board) => board.edit_history.at(-1).label);
  }

  onMapClick(event) {
    if (this.pending) return;
    const board = this.getBoard();
    if (this.mode !== "harbors") {
      const location = event.target.closest("[data-cell]")?.dataset.cell;
      const tile = board.tiles.find((item) => item.location === location);
      if (tile) this.select(tile);
      return;
    }
    const target = event.target.closest("[data-harbor-target]");
    if (target) {
      this.movePort(target.dataset.harborTarget);
      return;
    }
    const handle = event.target.closest("[data-port-index]");
    if (!handle) return;
    const index = Number(handle.dataset.portIndex);
    if (this.selectedPort !== null && this.selectedPort !== index) {
      const port = board.harbors[index];
      const tile = board.tiles.find((item) => item.x === port.x && item.y === port.y);
      this.movePort(tile.location + "," + port.edge);
    } else {
      this.selectedPort = this.selectedPort === index ? null : index;
      this.feedback = null;
      this.render();
    }
  }

  toggle(change) {
    if (!this.active) this.start();
    this.perform({ toggle: change.id }, () => change.active
      ? "Edit undone. Later edits were replayed."
      : "Edit restored. Later edits were replayed.", change.id);
  }

  async perform(command, label, refocusId = null) {
    if (!this.active || this.pending) return;
    const before = this.getBoard();
    const action = new AbortController();
    this.pending = action;
    this.feedback = null;
    this.render();
    try {
      const board = await this.submit(before, command, action.signal);
      if (this.pending !== action) return;
      const restoreFocus = this.map.contains(document.activeElement);
      this.clearSelection();
      this.comparison = { against: before.balance, priorNotes: setupNotes(before), caption: "Compared with the previous layout" };
      const oldNotes = new Set(this.comparison.priorNotes);
      const newNotes = setupNotes(board).filter((note) => !oldNotes.has(note));
      this.feedback = { text: label(board) + (newNotes.length ? " " + newNotes.length
        + (newNotes.length === 1 ? " new setup warning." : " new setup warnings.") : "") };
      this.apply(board);
      this.syncMap(restoreFocus);
    } catch (error) {
      if (this.pending === action) this.feedback = { error: true, text: error.message };
    } finally {
      if (this.pending === action) {
        this.pending = null;
        this.render();
        if (refocusId !== null) byId("history-action-" + refocusId)?.focus({ preventScroll: true });
      }
    }
  }

  onKey(event) {
    if (!this.active) return;
    if (event.key === "Escape" && !this.pending) {
      this.focusCell = this.selected?.location ?? this.focusCell;
      this.clearSelection();
      this.feedback = null;
      this.render();
      this.syncMap(true);
      return;
    }
    if (this.mode === "harbors") return;
    const nodes = Array.from(this.map.querySelectorAll('[data-cell][role="button"]'));
    const index = nodes.indexOf(event.target);
    if (index === -1) return;
    if (["Enter", " "].includes(event.key)) {
      event.preventDefault();
      this.select(this.getBoard().tiles.find((tile) => tile.location === nodes[index].dataset.cell));
    } else if (["ArrowRight", "ArrowLeft", "ArrowDown", "ArrowUp"].includes(event.key)) {
      event.preventDefault();
      const step = ["ArrowRight", "ArrowDown"].includes(event.key) ? 1 : -1;
      nodes[(index + step + nodes.length) % nodes.length].focus();
    }
  }

  syncMap(restoreFocus = false) {
    const keyboardTiles = this.active && this.mode !== "harbors";
    this.map.setAttribute("role", this.active ? "group" : "img");
    if (keyboardTiles) this.map.setAttribute("aria-describedby", "edit-keys");
    else this.map.removeAttribute("aria-describedby");
    const cells = Array.from(this.map.querySelectorAll("[data-cell]"));
    const candidates = keyboardTiles ? cells.filter((node) => {
      if (this.mode !== "islands") return node.classList.contains("land-cell");
      return node.classList.contains("water-cell") ? this.selected !== null : node.dataset.island !== "0";
    }) : [];
    const focused = candidates.find((node) => node.dataset.cell === this.focusCell) ?? candidates[0];
    for (const node of cells) {
      if (!candidates.includes(node)) {
        for (const name of ["role", "tabindex", "aria-label", "aria-pressed"]) node.removeAttribute(name);
        node.classList.remove("edit-first");
        continue;
      }
      const first = this.selected?.location === node.dataset.cell;
      node.setAttribute("role", "button");
      node.setAttribute("tabindex", node === focused ? "0" : "-1");
      node.setAttribute("aria-label", node.querySelector("title").textContent);
      node.setAttribute("aria-pressed", String(first));
      node.classList.toggle("edit-first", first);
    }
    if (keyboardTiles && restoreFocus) focused?.focus({ preventScroll: true });
  }

  renderHarbors() {
    const harborMode = this.active && this.mode === "harbors";
    byId("harbor-editor").hidden = !harborMode;
    if (!this.map.querySelector("#harbor-targets")) return;
    for (const node of this.map.querySelectorAll(".harbor")) {
      node.classList.toggle("edit-port-selected", harborMode && String(this.selectedPort) === node.dataset.portIndex);
    }
    const board = this.getBoard();
    const edges = harborMode && this.selectedPort !== null ? coastalEdges(board, this.selectedPort) : [];
    drawHarborTargets(this.map, edges);
    if (!harborMode) return;
    const source = byId("harbor-choice");
    source.replaceChildren(new Option("Choose a harbor", ""), ...board.harbors.map((port, i) => {
      const first = board.tiles.find((tile) => tile.x === port.x && tile.y === port.y);
      return new Option(harborName(port) + (first ? " at " + first.location : " (unplaced)"), String(i));
    }));
    source.value = this.selectedPort === null ? "" : String(this.selectedPort);
    source.disabled = Boolean(this.pending);
    const dest = byId("harbor-destination");
    const prior = dest.value;
    dest.replaceChildren(new Option("Choose an edge", ""), ...edges.map(({ tile, edge, label }) =>
      new Option(label, tile.location + "," + edge)));
    dest.value = edges.some(({ tile, edge }) => tile.location + "," + edge === prior) ? prior : "";
    dest.disabled = Boolean(this.pending) || this.selectedPort === null;
    byId("move-harbor").disabled = dest.disabled || !dest.value;
  }

  renderImpact() {
    byId("edit-impact").hidden = !this.comparison;
    if (!this.comparison) return;
    const board = this.getBoard();
    const { balance } = board;
    const before = this.comparison.against;
    const chips = [
      deltaChip("Main island gap", balance.main_production.spread - before.main_production.spread, "pips", false),
      deltaChip("Opening chance", balance.opening.roll_percent - before.opening.roll_percent, "percentage points", true),
      deltaChip("Whole-board gap", balance.production.spread - before.production.spread, "pips", false),
    ];
    const variety = balance.opening.low_resources - before.opening.low_resources;
    const gap = balance.opening.median_gap - before.opening.median_gap;
    if (variety) chips.push(deltaChip("Opening variety", variety, "resources", true));
    if (gap) chips.push(deltaChip("Gap between seats", gap, "pips", false));
    byId("edit-comparison").textContent = this.comparison.caption;
    byId("edit-deltas").replaceChildren(...chips);
    const notes = byId("edit-notes");
    const warnings = setupNotes(board).filter((note) => !this.comparison.priorNotes.includes(note));
    const visible = warnings.slice(0, 3);
    if (warnings.length > visible.length) visible.push("See Setup warnings for the full list.");
    notes.hidden = visible.length === 0;
    notes.replaceChildren(...visible.map((text) => {
      const li = document.createElement("li");
      li.textContent = text;
      return li;
    }));
  }

  renderHistory() {
    const board = this.getBoard();
    const disabled = Boolean(this.pending);
    const view = [board, this.active, disabled];
    if (this.historyView?.every((part, i) => part === view[i])) return;
    this.historyView = view;
    const history = this.history;
    byId("edit-history-panel").hidden = !this.active && !history.length;
    byId("edit-history-empty").hidden = history.length > 0;
    byId("reset-edits").disabled = disabled || !history.some((entry) => entry.active);
    const rows = history.map((entry, i) => {
      const row = document.createElement("li");
      row.dataset.active = String(entry.active);
      const label = document.createElement("p");
      label.textContent = (i + 1) + ". " + entry.label;
      if (!entry.active || entry.effective === false) {
        const undone = document.createElement("span");
        undone.className = "history-state";
        undone.textContent = !entry.active ? "Undone" : "No change on replay";
        label.append(undone);
      }
      const button = document.createElement("button");
      button.id = "history-action-" + entry.id;
      button.className = "button quiet";
      button.type = "button";
      button.textContent = entry.active ? "Undo" : "Restore";
      button.setAttribute("aria-label", button.textContent + " edit " + (i + 1));
      button.disabled = disabled;
      button.addEventListener("click", () => this.toggle(entry));
      row.append(label, button);
      return row;
    });
    byId("edit-history-list").replaceChildren(...rows);
  }

  render() {
    byId("board-editor").hidden = !this.active;
    byId("edit-board").setAttribute("aria-expanded", String(this.active));
    this.chart.dataset.editing = String(this.active);
    this.chart.dataset.editMode = this.active ? this.mode : "";
    if (this.active) {
      byId("undo-swap").disabled = Boolean(this.pending) || !this.history.some((entry) => entry.active);
      byId("finish-edit").disabled = Boolean(this.pending);
      for (const button of this.modeButtons) {
        button.disabled = Boolean(this.pending);
        button.setAttribute("aria-pressed", String(button.dataset.kind === this.mode));
      }
      let hint;
      if (this.pending) {
        hint = "Updating the layout…";
      } else if (this.mode === "harbors") {
        hint = this.selectedPort === null ? "Pick a harbor on the map or from the list."
          : "Pick a highlighted coastal edge. Selecting an occupied edge trades the harbor positions.";
      } else if (this.mode === "islands") {
        hint = this.selected ? this.selected.location + " selected. Pick a highlighted sea hex."
          : "Pick an outer-island tile, then a sea hex. The number token moves with the tile.";
      } else if (this.selected) {
        hint = this.selected.location + " selected. Pick another land hex.";
      } else {
        hint = this.mode === "terrain" ? "Pick two land hexes to swap their terrain."
          : "Pick two land hexes to swap their number tokens.";
      }
      byId("edit-hint").textContent = hint;
      const feedback = byId("edit-feedback");
      feedback.textContent = this.feedback?.text ?? "";
      feedback.hidden = !this.feedback;
      feedback.dataset.tone = this.feedback?.error ? "error" : "ok";
      this.renderImpact();
    }
    this.syncMap();
    this.renderHarbors();
    this.renderHistory();
    this.update();
  }
}
