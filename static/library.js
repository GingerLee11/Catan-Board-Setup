// Board references are sufficient to restore exact layouts with a versioned generator.
export const LIBRARY_KEY = "catan-board-builder.library.v1";
const RECENT_LIMIT = 25;

export function boardReference(board) {
  return { players: board.players, seed: board.seed, version: board.version, gold: board.gold ?? 3 };
}

export function boardKey(board) {
  if (!board) return "";
  const { players, seed, version, gold } = boardReference(board);
  return [version, players, gold, seed].join(":");
}

function clean(entries) {
  if (!Array.isArray(entries)) return [];
  const found = new Set();
  const result = [];
  for (const value of entries) {
    if (!value || ![5, 6].includes(value.players) || ![2, 3, 4].includes(value.gold)
        || !Number.isInteger(value.seed) || value.seed < 0 || value.seed > 0xffffffff
        || !Number.isInteger(value.version) || value.version < 1 || value.version > 9999
        || (value.version === 1 && value.gold !== 3)) continue;
    const key = boardKey(value);
    if (found.has(key)) continue;
    found.add(key);
    result.push(boardReference(value));
  }
  return result;
}

export class BoardLibrary {
  recent = [];
  saved = [];
  persistent = true;

  constructor() {
    this.reload();
  }

  reload() {
    // Preserve this tab's in-memory boards if the browser blocks local storage.
    if (!this.persistent) return;
    let raw;
    try {
      raw = localStorage.getItem(LIBRARY_KEY);
    } catch {
      this.persistent = false;
      return;
    }
    let data;
    try {
      data = JSON.parse(raw);
    } catch {
      data = null;
    }
    this.recent = clean(data?.recent).slice(0, RECENT_LIMIT);
    this.saved = clean(data?.saved);
  }

  persist() {
    if (!this.persistent) return;
    try {
      localStorage.setItem(LIBRARY_KEY, JSON.stringify({ recent: this.recent, saved: this.saved }));
    } catch {
      this.persistent = false;
    }
  }

  remember(board, replaced = null) {
    this.reload();
    const key = boardKey(board);
    if (!replaced && this.recent.some((entry) => boardKey(entry) === key)) return;
    const front = [boardReference(board)];
    if (replaced && boardKey(replaced) !== key) front.push(boardReference(replaced));
    const keys = new Set(front.map(boardKey));
    this.recent = [...front, ...this.recent.filter((entry) => !keys.has(boardKey(entry)))].slice(0, RECENT_LIMIT);
    this.persist();
  }

  previous(board) {
    const index = this.recent.findIndex((entry) => boardKey(entry) === boardKey(board));
    return this.recent[index + 1] ?? null;
  }

  isSaved(board) {
    return this.saved.some((entry) => boardKey(entry) === boardKey(board));
  }

  toggleSaved(board) {
    this.reload();
    const wasSaved = this.isSaved(board);
    if (wasSaved) {
      this.saved = this.saved.filter((entry) => boardKey(entry) !== boardKey(board));
    } else {
      this.saved = [boardReference(board), ...this.saved];
    }
    this.persist();
    return !wasSaved;
  }
}
