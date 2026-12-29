// Board references are sufficient to restore exact layouts with a versioned generator.
export const LIBRARY_KEY = "catan-board-builder.library.v1";
const RECENT_LIMIT = 25;

export function boardReference(board) {
  const ref = { players: board.players, seed: board.seed, version: board.version, gold: board.gold ?? 3 };
  if (board.priorities) ref.priorities = board.priorities;
  if (board.comparison) ref.comparison = board.comparison;
  if (board.layout) {
    ref.layout = board.layout;
    if (board.layout_off) ref.layout_off = true;
  }
  if (board.edits) ref.edits = board.edits;
  return ref;
}

export function boardKey(board) {
  if (!board) return "";
  const { players, seed, version, gold } = boardReference(board);
  return [version, players, gold, seed, board.layout ?? "", board.layout_off ? "off" : "", board.edits ?? "",
    board.priorities ?? "", board.comparison ?? ""].join(":");
}

export function layoutTag(board) {
  if (!board.layout && !board.edits) return "";
  // A short display tag, never used as the key for restoring a layout.
  let hash = 0;
  for (const char of boardKey(board)) hash = (Math.imul(hash, 31) + char.charCodeAt(0)) >>> 0;
  return "History " + hash.toString(36).toUpperCase().padStart(5, "0").slice(-5);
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
    if (value.layout !== undefined && (typeof value.layout !== "string"
        || (value.layout && (value.layout.length !== 1 + 2 * (35 + value.gold)
          || !/^1(?:[bwogsx][2345689abc]){37,39}$/.test(value.layout))))) continue;
    const land = 35 + value.gold;
    const editPattern = new RegExp("^(?:[tnmTNM][0-9]{4}|[hH][0-9a-z][0-9]{3}|[cC][0-4]{5}[a-s]{38}|[rR][0-4]{5}1(?:[bwogsx][2345689abc]){"
      + land + "})*$");
    if (value.edits !== undefined && (typeof value.edits !== "string" || value.edits.length > 6000
        || !editPattern.test(value.edits))) continue;
    if (value.layout_off !== undefined && typeof value.layout_off !== "boolean") continue;
    if (value.priorities !== undefined && (typeof value.priorities !== "string" || !/^[0-4]{5}$/.test(value.priorities))) continue;
    if (value.comparison !== undefined && (!value.priorities || typeof value.comparison !== "string"
        || !/^[0-9]{21}$/.test(value.comparison))) continue;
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
