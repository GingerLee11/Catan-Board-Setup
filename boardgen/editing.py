"""Replay board edits and explain placement tradeoffs without blocking them."""

from collections import Counter
from dataclasses import dataclass, replace
import re

from .balance import Balance, score_board
from .generator import Board, MAX_PRODUCTION_SPREAD, MIN_OPENING_HITS, MIN_OPENING_RESOURCES, tile_warnings
from .harbors import central_sector, coastal_sites, harbors_too_close
from .scenario import (
    ACCESSIBLE_HARBORS_VERSION, BOARD, CELL_NAMES, HARBOR_COVERAGE_VERSION, NEIGHBORS, PIPS, SPACED_HARBORS_VERSION,
    VERTICES, Harbor, Tile,
)

_TERRAIN_CODES = dict(zip("bwogsx", ("brick", "wood", "ore", "grain", "sheep", "gold")))
_NUMBER_CODES = {format(number, "x"): number for number in PIPS}
_CELL_INDEX = {CELL_NAMES[cell]: i for i, cell in enumerate(BOARD)}
_COORD_INDEX = {cell: i for i, cell in enumerate(BOARD)}
_EDGE_NAMES = ("northeast", "east", "southeast", "southwest", "west", "northwest")
_PORT_NAMES = {"generic": "3:1 general", "brick": "2:1 brick", "wood": "2:1 lumber", "ore": "2:1 ore",
               "grain": "2:1 grain", "sheep": "2:1 wool"}
_MAX_HISTORY = 512
_HARBOR_INDEX_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


class EditError(ValueError):
    """A bad command or a layout that cannot be represented by the pieces."""


@dataclass(frozen=True, slots=True)
class Change:
    kind: str
    a: int
    b: int
    edge: int | None = None
    active: bool = True

    def encode(self) -> str:
        code = self.kind if self.active else self.kind.upper()
        if self.kind == "h":
            return f"{code}{_HARBOR_INDEX_DIGITS[self.a]}{self.b:02}{self.edge}"
        return f"{code}{self.a:02}{self.b:02}"

    def label(self, base: Board) -> str:
        if self.kind == "h":
            return f"Moved the {_PORT_NAMES[base.harbors[self.a].kind]} harbor to {self.destination}."
        pieces = "terrain" if self.kind == "t" else "tokens"
        return f"Swapped {pieces} at {base.tiles[self.a].location} and {base.tiles[self.b].location}."

    @property
    def destination(self) -> str:
        return f"{CELL_NAMES[BOARD[self.b]]} {_EDGE_NAMES[self.edge]} edge"


def _decode_layout(base: Board, layout: str) -> list[Tile]:
    """Restore links created by the first editor, which only stored the result."""
    expected = 1 + 2 * sum(tile.island is not None for tile in base.tiles)
    if not layout.startswith("1") or len(layout) != expected:
        raise EditError("This edited board link has an invalid layout.")
    codes = iter(zip(layout[1::2], layout[2::2]))
    tiles = []
    for tile in base.tiles:
        if tile.island is None:
            tiles.append(tile)
            continue
        terrain, number = next(codes)
        if terrain not in _TERRAIN_CODES or number not in _NUMBER_CODES:
            raise EditError("This edited board link contains an unknown tile or token.")
        tiles.append(replace(tile, terrain=_TERRAIN_CODES[terrain], number=_NUMBER_CODES[number]))
    if (Counter(t.terrain for t in tiles) != Counter(t.terrain for t in base.tiles)
            or Counter(t.number for t in tiles) != Counter(t.number for t in base.tiles)):
        raise EditError("This edited board link does not use the original pieces.")
    return tiles


def _check_change(base: Board, change: Change) -> Change:
    if not 0 <= change.b < len(base.tiles):
        raise EditError("Choose a hex on the board.")
    dest = base.tiles[change.b]
    if change.kind == "h":
        edge = change.edge
        if not 0 <= change.a < len(base.harbors):
            raise EditError("Choose a harbor on the board.")
        if dest.island is None or edge is None or not 0 <= edge < 6:
            raise EditError("A harbor needs a coastal edge.")
        water = _COORD_INDEX.get(NEIGHBORS[dest.cell][edge])
        if water is None or base.tiles[water].island is not None:
            raise EditError("Choose a coastal edge that faces a water hex on the map.")
    else:
        if not 0 <= change.a < len(base.tiles) or change.a == change.b:
            raise EditError("Choose two different hexes on the board.")
        if base.tiles[change.a].island is None or dest.island is None:
            raise EditError("Only land hexes can be swapped. The island shapes stay fixed.")
    return change


def _decode_edits(base: Board, encoded: str) -> list[Change]:
    if len(encoded) > 5 * _MAX_HISTORY:
        raise EditError("That edit history is too long for a share link.")
    if not re.fullmatch(r"(?:[tnTN][0-9]{4}|[hH][0-9a-z][0-9]{3})*", encoded):
        raise EditError("This edited board link has an invalid edit history.")
    result = []
    for i in range(0, len(encoded), 5):
        code, a, b, c, d = encoded[i:i + 5]
        kind = code.lower()
        change = (Change(kind, int(a, 36), int(b + c), int(d), code.islower()) if kind == "h"
                  else Change(kind, int(a + b), int(c + d), active=code.islower()))
        result.append(_check_change(base, change))
    return result


def _parse_swap(base: Board, move: str) -> Change:
    parts = move.split(",", 3) if len(move) <= 24 else []
    if len(parts) != 3 or parts[0] not in ("terrain", "numbers"):
        raise EditError("Choose terrain or number tokens and two hexes to swap.")
    kind, first, second = parts
    if first not in _CELL_INDEX or second not in _CELL_INDEX:
        raise EditError("Choose two different hexes on the board.")
    return _check_change(base, Change(kind[0], _CELL_INDEX[first], _CELL_INDEX[second]))


def _parse_harbor(base: Board, move: str) -> Change:
    parts = move.split(",", 3) if len(move) <= 12 else []
    if (len(parts) != 3 or not re.fullmatch(r"0|[1-9][0-9]?", parts[0]) or
            parts[1] not in _CELL_INDEX or parts[2] not in ("0", "1", "2", "3", "4", "5")):
        raise EditError("Choose a harbor and a coastal edge.")
    return _check_change(base, Change("h", int(parts[0]), _CELL_INDEX[parts[1]], int(parts[2])))


def _apply(change: Change, tiles: list[Tile], harbors: list[Harbor]) -> bool:
    if change.kind == "h":
        old = harbors[change.a]
        coast = tiles[change.b].cell
        edge = change.edge
        if (old.cell, old.edge) == (coast, edge):
            return False
        target_water = NEIGHBORS[coast][edge]
        for i, other in enumerate(harbors):
            if i != change.a and NEIGHBORS[other.cell][other.edge] == target_water:
                # Keep one physical marker per sea hex. Selecting an occupied
                # water hex trades positions with that harbor.
                harbors[i] = replace(other, cell=old.cell, edge=old.edge)
                break
        harbors[change.a] = replace(old, cell=coast, edge=edge)
        return True
    field = "terrain" if change.kind == "t" else "number"
    a, b = tiles[change.a], tiles[change.b]
    first, second = getattr(a, field), getattr(b, field)
    if first == second:
        return False
    tiles[change.a], tiles[change.b] = replace(a, **{field: second}), replace(b, **{field: first})
    return True


def _balance_notes(balance: Balance) -> list[str]:
    opening, production = balance.opening, balance.production
    notes = []
    if opening.low_roll_hits < MIN_OPENING_HITS:
        notes.append("Opening roll coverage is below the generator’s usual cutoff.")
    if opening.low_resources < MIN_OPENING_RESOURCES:
        notes.append("Weaker opening pairs reach fewer than four basic resources.")
    if production.spread > MAX_PRODUCTION_SPREAD:
        notes.append(f"The production gap is above the generator’s {MAX_PRODUCTION_SPREAD}-pip cutoff.")
    return notes


def _placement_notes(base: Board, board: Board) -> list[str]:
    notes = list(tile_warnings(board.tiles))
    by_cell = {tile.cell: tile for tile in board.tiles}
    central = [tile for tile in board.tiles if tile.island == 0]
    original_central = [tile for tile in base.tiles if tile.island == 0]
    if Counter(t.terrain for t in central) != Counter(t.terrain for t in original_central):
        notes.append("The central island no longer has its original mix of terrain.")
    if Counter(t.number for t in central) != Counter(t.number for t in original_central):
        notes.append("The central island no longer has its original mix of number tokens.")
    occupied_corners = {}
    outer = set()
    central_ports = 0
    for harbor in board.harbors:
        tile = by_cell[harbor.cell]
        if harbor.kind == tile.terrain:
            notes.append(f"The {_PORT_NAMES[harbor.kind]} harbor at {tile.location} matches its coastal terrain.")
        label = f"{tile.location} {_EDGE_NAMES[harbor.edge]}"
        vertices = VERTICES[harbor.cell]
        edge_vertices = (vertices[harbor.edge], vertices[(harbor.edge + 1) % 6])
        for vertex in edge_vertices:
            if vertex in occupied_corners:
                notes.append(f"Harbors at {occupied_corners[vertex]} and {label} share a settlement corner.")
            occupied_corners[vertex] = label
        if tile.island == 0:
            central_ports += 1
        else:
            outer.add(tile.island)
    if board.version >= HARBOR_COVERAGE_VERSION:
        served = outer | ({0} if central_ports else set())
        missing = sorted({tile.island for tile in board.tiles if tile.island is not None} - served)
        for island in missing:
            name = "central island" if island == 0 else f"outer island {island}"
            notes.append(f"The {name} has no harbor.")
        current = {(site.cell, site.edge): site for sites in coastal_sites(board.tiles).values() for site in sites}
        original = {(site.cell, site.edge): site for sites in coastal_sites(base.tiles).values() for site in sites}
        for harbor, prior in zip(board.harbors, base.harbors):
            site = current[harbor.cell, harbor.edge]
            peak = site.rank[0]
            prior_peak = original[prior.cell, prior.edge].rank[0]
            label = f"{CELL_NAMES[harbor.cell]} {_EDGE_NAMES[harbor.edge]}"
            if board.version >= ACCESSIBLE_HARBORS_VERSION:
                isolated, red = site.access_penalty
                if isolated:
                    notes.append(f"At {label}, neither harbor corner touches two land tiles.")
                if red:
                    notes.append(f"The harbor at {label} sits on a red {site.host_number} tile.")
            if peak >= 7 and peak > prior_peak:
                notes.append(f"The harbor at {label} reaches a {peak}-pip corner, up from its original {prior_peak}.")
    elif central_ports != 6 or len(outer) != 3:
        notes.append("The suggested mix is six central harbors and one each on three outer islands.")
    if board.version >= SPACED_HARBORS_VERSION:
        covered = {central_sector(port.cell, port.edge)
                   for port in board.harbors if by_cell[port.cell].island == 0}
        missing = [name for i, name in enumerate(_EDGE_NAMES) if i not in covered]
        if missing:
            notes.append("Central coast without a harbor: " + ", ".join(missing) + ".")
        for i, a in enumerate(board.harbors):
            for b in board.harbors[i + 1:]:
                if by_cell[a.cell].island == by_cell[b.cell].island and harbors_too_close(a, b):
                    first = f"{CELL_NAMES[a.cell]} {_EDGE_NAMES[a.edge]}"
                    second = f"{CELL_NAMES[b.cell]} {_EDGE_NAMES[b.edge]}"
                    notes.append(f"Harbors at {first} and {second} need more space on the same island.")
    return notes


def edited_payload(base: Board, layout: str = "", edits: str = "", *, layout_off: bool = False,
                   move: str | None = None, harbor: str | None = None, toggle: str | None = None,
                   reset: bool = False) -> dict:
    if sum((move is not None, harbor is not None, toggle is not None, reset)) > 1:
        raise EditError("Choose one editing action at a time.")
    imported = _decode_layout(base, layout) if layout else None
    changes = _decode_edits(base, edits)
    if toggle == "layout" and imported is not None:
        layout_off = not layout_off
    elif toggle is not None:
        if not re.fullmatch(r"[0-9]{1,3}", toggle) or int(toggle) >= len(changes):
            raise EditError("That edit isn't in the history.")
        index = int(toggle)
        changes[index] = replace(changes[index], active=not changes[index].active)
    if reset:
        layout_off = imported is not None
        changes = [replace(change, active=False) for change in changes]

    tiles = imported if imported is not None and not layout_off else list(base.tiles)
    harbors = list(base.harbors)
    applied = [change.active and _apply(change, tiles, harbors) for change in changes]
    if move is not None or harbor is not None:
        if len(changes) >= _MAX_HISTORY:
            raise EditError("This board has reached the shareable edit history limit.")
        addition = _parse_swap(base, move) if move is not None else _parse_harbor(base, harbor)
        if not _apply(addition, tiles, harbors):
            raise EditError("That move wouldn't change the board. Pick a different destination.")
        changes.append(addition)
        applied.append(True)
    if not layout and not changes:
        return base.to_dict()

    tile_tuple = tuple(tiles)
    result = replace(base, tiles=tile_tuple, harbors=tuple(harbors),
                     balance=base.balance if tile_tuple == base.tiles else score_board(tile_tuple, base.players))
    history = []
    if layout:
        history.append({"id": "layout", "label": "Imported terrain and token layout.", "active": not layout_off})
    history.extend({"id": str(i), "label": change.label(base), "active": change.active,
                    "effective": effective}
                   for i, (change, effective) in enumerate(zip(changes, applied)))
    return {
        **result.to_dict(),
        **({"layout": layout, "layout_off": layout_off} if layout else {}),
        "edits": "".join(change.encode() for change in changes),
        "edit_history": history,
        "at_original": result.tiles == base.tiles and result.harbors == base.harbors,
        "original_balance": base.balance.to_dict(),
        "balance_notes": _balance_notes(result.balance),
        "placement_notes": _placement_notes(base, result),
    }
