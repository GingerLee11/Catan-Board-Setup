const byId = (id) => document.getElementById(id);
const priorities = ["Much less", "Less", "Even", "More", "Much more"];

export class OpeningFocus {
  constructor(submit) {
    this.board = null;
    this.form = byId("focus-form");
    this.sliders = [...this.form.querySelectorAll("[data-focus-resource]")];
    this.sliders.forEach((slider) => slider.addEventListener("input", () => this.paintLevels()));
    byId("even-focus").addEventListener("click", () => {
      this.sliders.forEach((slider) => { slider.value = "0"; });
      this.paintLevels();
    });
    this.form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (byId("rebalance").disabled) return;
      submit(this.sliders.map((slider) => Number(slider.value) + 2).join(""));
    });
  }

  paintLevels() {
    const levels = this.sliders.map((slider) => {
      const level = Number(slider.value);
      const label = priorities[level + 2];
      byId("focus-level-" + slider.dataset.focusResource).value = label;
      slider.setAttribute("aria-valuetext", label);
      return level;
    });
    const distance = Math.max(...levels) - Math.min(...levels);
    const preview = byId("focus-preview");
    preview.textContent = distance >= 3
      ? "Large priority differences can make other resources harder to reach. Check the warnings after the draw."
      : !distance && levels[0] !== 0 ? "Equal settings give all five resources the same priority." : "";
    preview.hidden = !preview.textContent;
  }

  paintBoard(board) {
    if (!this.board && board.opening_focus) byId("focus-panel").open = true;
    this.board = board;
    const activeFocus = board.opening_focus ?? {};
    byId("focus-applied").hidden = !board.opening_focus;
    for (const slider of this.sliders) {
      const resource = slider.dataset.focusResource;
      slider.value = activeFocus[resource] ?? 0;
      const cell = byId("focus-access-" + resource);
      const access = board.opening_access?.[resource]?.percent;
      const before = board.before_opening_access?.[resource]?.percent;
      cell.textContent = access === undefined ? "—" : access + "%";
      if (access !== undefined && before !== undefined && access !== before) {
        const change = document.createElement("span");
        change.className = access > before ? "focus-up" : "focus-down";
        change.textContent = " (" + (access > before ? "+" : "−") + Math.abs(access - before) + " pts)";
        cell.append(change);
      }
    }
    const notes = board.focus_notes ?? [];
    byId("focus-notes").hidden = !notes.length;
    byId("focus-notes").replaceChildren(...notes.map((note) => {
      const item = document.createElement("li");
      item.textContent = note;
      return item;
    }));
    this.paintLevels();
    this.feedback("");
  }

  setBusy(disabled, rebalancing) {
    for (const slider of this.sliders) slider.disabled = disabled;
    byId("even-focus").disabled = disabled;
    const button = byId("rebalance");
    button.disabled = disabled;
    button.textContent = rebalancing ? "Rebalancing…" : "Rebalance";
    this.form.setAttribute("aria-busy", String(rebalancing));
  }

  feedback(message, error = false) {
    const box = byId("focus-feedback");
    box.textContent = message;
    box.hidden = !message;
    box.dataset.tone = error ? "error" : "normal";
  }
}
