"""Replay board edits and explain placement tradeoffs without blocking them."""

from collections import Counter, defaultdict, deque
from dataclasses import asdict, dataclass, replace
from random import Random
import re
import secrets
from string import ascii_lowercase

from .balance import Balance, analyze_opening
from .generator import Board, MAX_PRODUCTION_SPREAD, MIN_OPENING_HITS, MIN_OPENING_RESOURCES, islands, tile_warnings
from .harbors import central_sector, coastal_sites, harbors_too_close
from .rebalance import FocusComparison, comparison_notes, decode_focus, encode_focus, focus_notes, rebalance_main
from .relocation import relocate
from .scenario import (
    ACCESSIBLE_HARBORS_VERSION, BASICS, BOARD, BOARD_SET, CELL_NAMES, HARBOR_COVERAGE_VERSION, MAIN, MAIN_SET,
    NEIGHBORS, PIPS, SPACED_HARBORS_VERSION, VERTICES, Harbor, Tile,
)

_TERRAIN_CODES = dict(zip("bwogsx", ("brick", "wood", "ore", "grain", "sheep", "gold")))
_NUMBER_CODES = {format(number, "x"): number for number in PIPS}
_CELL_INDEX = {CELL_NAMES[cell]: i for i, cell in enumerate(BOARD)}
_MAIN_INDICES = tuple(i for i, cell in enumerate(BOARD) if cell in MAIN_SET)
_MAIN_ORDER = ascii_lowercase[:len(MAIN)]
_EDGE_NAMES = ("northeast", "east", "southeast", "southwest", "west", "northwest")
_PORT_NAMES = {"generic": "3:1 general", "brick": "2:1 brick", "wood": "2:1 lumber", "ore": "2:1 ore",
               "grain": "2:1 grain", "sheep": "2:1 wool"}
_MAX_HISTORY = 512
_MAX_LOG_LENGTH = 6000
_HARBOR_INDEX_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"
_TERRAIN_TO_CODE = {name: code for code, name in _TERRAIN_CODES.items()}
_SIMPLE_EDIT = re.compile(r"[tnmTNM][0-9]{4}|[hH][0-9a-z][0-9]{3}")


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
        if self.kind == "m":
            return f"Moved the island tile from {base.tiles[self.a].location} to {base.tiles[self.b].location}."
        pieces = "terrain" if self.kind == "t" else "tokens"
        return f"Swapped {pieces} at {base.tiles[self.a].location} and {base.tiles[self.b].location}."

    @property
    def destination(self) -> str:
        return f"{CELL_NAMES[BOARD[self.b]]} {_EDGE_NAMES[self.edge]} edge"


@dataclass(frozen=True, slots=True)
class RebalanceChange:
    levels: tuple[int, ...]
    tiles: tuple[Tile, ...]
    active: bool = True

    def encode(self) -> str:
        # Store the arrangement, not a promise to run the search again. A
        # saved rebalance remains exact even if the search changes.
        layout = "1" + "".join(_TERRAIN_TO_CODE[t.terrain] + format(t.number, "x")
                                for t in self.tiles if t.number is not None)
        return ("r" if self.active else "R") + encode_focus(self.levels) + layout

    def label(self, base: Board) -> str:
        return _rebalance_label("starting resources", self.levels)


@dataclass(frozen=True, slots=True)
class MainRebalance:
    levels: tuple[int, ...]
    terrain: tuple[int, ...]
    numbers: tuple[int, ...]
    active: bool = True

    @classmethod
    def between(cls, levels: tuple[int, ...], before: tuple[Tile, ...], after: tuple[Tile, ...]) -> "MainRebalance":
        # Store orders of the existing pieces so undoing an earlier swap
        # cannot duplicate inventory or overwrite any changes to the coast.
        orders = []
        for field in ("terrain", "number"):
            positions = defaultdict(deque)
            for offset, index in enumerate(_MAIN_INDICES):
                positions[getattr(before[index], field)].append(offset)
            orders.append(tuple(positions[getattr(after[index], field)].popleft() for index in _MAIN_INDICES))
        return cls(levels, *orders)

    def encode(self) -> str:
        order = "".join(_MAIN_ORDER[index] for index in (*self.terrain, *self.numbers))
        return ("c" if self.active else "C") + encode_focus(self.levels) + order

    def label(self, base: Board) -> str:
        return _rebalance_label("the main island", self.levels)


Edit = Change | RebalanceChange | MainRebalance


def _rebalance_label(scope: str, levels: tuple[int, ...]) -> str:
    names = ("Brick", "Lumber", "Ore", "Grain", "Wool")
    changed = ", ".join(f"{name} {level:+d}" for name, level in zip(names, levels) if level)
    return f"Rebalanced {scope} ({changed})." if changed else f"Rebalanced {scope} evenly."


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
    if change.kind == "h":
        edge = change.edge
        if not 0 <= change.a < len(base.harbors):
            raise EditError("Choose a harbor on the board.")
        if edge is None or not 0 <= edge < 6 or NEIGHBORS[BOARD[change.b]][edge] not in BOARD_SET:
            raise EditError("Choose a coastal edge that faces a water hex on the map.")
    else:
        if not 0 <= change.a < len(base.tiles) or change.a == change.b:
            raise EditError("Choose two different hexes on the board.")
        if change.kind == "m" and (BOARD[change.a] in MAIN_SET or BOARD[change.b] in MAIN_SET):
            raise EditError("Choose an outer-island tile and a sea hex.")
    return change


def _parse_focus(code: str) -> tuple[int, ...]:
    try:
        return decode_focus(code)
    except ValueError as exc:
        raise EditError(str(exc)) from exc


def _decode_edits(base: Board, encoded: str) -> list[Edit]:
    if len(encoded) > _MAX_LOG_LENGTH:
        raise EditError("That edit history is too long for a share link.")
    result = []
    snapshot_size = 1 + 2 * sum(tile.island is not None for tile in base.tiles)
    index = 0
    while index < len(encoded):
        if len(result) >= _MAX_HISTORY:
            raise EditError("That edit history is too long for a share link.")
        if encoded[index] in "cC":
            layout_start = index + 1 + len(BASICS)
            token_start = layout_start + len(MAIN)
            end = token_start + len(MAIN)
            terrain, numbers = encoded[layout_start:token_start], encoded[token_start:end]
            if any("".join(sorted(order)) != _MAIN_ORDER for order in (terrain, numbers)):
                raise EditError("This edited board link has an invalid main-island arrangement.")
            levels = _parse_focus(encoded[index + 1:layout_start])
            result.append(MainRebalance(levels, tuple(map(_MAIN_ORDER.index, terrain)),
                                        tuple(map(_MAIN_ORDER.index, numbers)), encoded[index].islower()))
        elif encoded[index] in "rR":
            layout_start = index + 1 + len(BASICS)
            end = layout_start + snapshot_size
            levels = _parse_focus(encoded[index + 1:layout_start])
            tiles = tuple(_decode_layout(base, encoded[layout_start:end]))
            result.append(RebalanceChange(levels, tiles, encoded[index].islower()))
        else:
            end = index + 5
            chunk = encoded[index:end]
            if not _SIMPLE_EDIT.fullmatch(chunk):
                raise EditError("This edited board link has an invalid edit history.")
            code, a, b, c, d = chunk
            kind = code.lower()
            change = (Change(kind, int(a, 36), int(b + c), int(d), code.islower()) if kind == "h"
                      else Change(kind, int(a + b), int(c + d), active=code.islower()))
            result.append(_check_change(base, change))
        index = end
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


def _parse_relocation(base: Board, move: str) -> Change:
    first, _, second = move.partition(",")
    if first not in _CELL_INDEX or second not in _CELL_INDEX:
        raise EditError("Choose an outer-island tile and a sea hex.")
    return _check_change(base, Change("m", _CELL_INDEX[first], _CELL_INDEX[second]))


def _placement_error(change: Change, tiles: list[Tile]) -> str | None:
    destination = tiles[change.b]
    if change.kind == "h":
        water = NEIGHBORS[destination.cell][change.edge]
        if destination.island is None or any(tile.cell == water and tile.island is not None for tile in tiles):
            return "Choose a coastal edge that faces a water hex on the map."
    elif change.kind == "m":
        if tiles[change.a].island in (0, None) or destination.island is not None:
            return "Choose an outer-island tile and a sea hex."
    elif tiles[change.a].island is None or destination.island is None:
        return "Choose two land hexes to swap."
    return None


def _apply(change: Edit, tiles: list[Tile], harbors: list[Harbor], *, new: bool = False) -> bool:
    if isinstance(change, MainRebalance):
        start = [tiles[index] for index in _MAIN_INDICES]
        result = [replace(tile, terrain=start[a].terrain, number=start[b].number)
                  for tile, a, b in zip(start, change.terrain, change.numbers)]
        for index, tile in zip(_MAIN_INDICES, result):
            tiles[index] = tile
        return result != start
    if isinstance(change, RebalanceChange):
        if any((a.island is None) != (b.island is None) for a, b in zip(tiles, change.tiles)):
            return False
        moved = tuple(tiles) != change.tiles
        tiles[:] = change.tiles
        return moved
    error = _placement_error(change, tiles)
    if error:
        if new:
            raise EditError(error)
        # An earlier edit can be undone even when a later move used its coast.
        return False
    if change.kind == "m":
        relocate(tiles, harbors, change.a, change.b)
        return True
    if change.kind == "h":
        old = harbors[change.a]
        coast = tiles[change.b].cell
        edge = change.edge
        if (old.cell, old.edge) == (coast, edge):
            return False
        target_water = NEIGHBORS[coast][edge]
        for i, other in enumerate(harbors):
            if i != change.a and other.cell is not None and NEIGHBORS[other.cell][other.edge] == target_water:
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
        notes.append(f"The whole-board production gap exceeds the {MAX_PRODUCTION_SPREAD}-pip target for a new draw.")
    return notes


def _placement_notes(base: Board, board: Board) -> list[str]:
    notes = []
    outer_tiles = [tile for tile in board.tiles if tile.island not in (0, None)]
    sizes = Counter(tile.island for tile in outer_tiles)
    if len(sizes) != 5:
        notes.append(f"Found {len(sizes)} outer land groups. The suggested setup uses five outer islands.")
    singletons = [tile.location for tile in outer_tiles if sizes[tile.island] == 1]
    if singletons:
        notes.append("One-tile islands at " + ", ".join(singletons) + ".")
    if any(size > 7 for size in sizes.values()):
        notes.append("An outer island is larger than the suggested seven-tile maximum.")
    if any(neighbor in MAIN_SET for tile in outer_tiles for neighbor in NEIGHBORS[tile.cell]):
        notes.append("Outer land touches the main island. A water gap makes the island bonus clear.")
    placed = [port for port in board.harbors if port.cell is not None]
    unplaced = len(board.harbors) - len(placed)
    if unplaced == 1:
        notes.append("One harbor needs a coastal edge. Use Move harbors to place it.")
    elif unplaced > 1:
        notes.append(f"{unplaced} harbors need coastal edges. Use Move harbors to place them.")
    notes.extend(tile_warnings(board.tiles))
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
    for harbor in placed:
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
            if harbor.cell is None:
                continue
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
                   for port in placed if by_cell[port.cell].island == 0}
        missing = [name for i, name in enumerate(_EDGE_NAMES) if i not in covered]
        if missing:
            notes.append("Central coast without a harbor: " + ", ".join(missing) + ".")
        for i, a in enumerate(placed):
            for b in placed[i + 1:]:
                if by_cell[a.cell].island == by_cell[b.cell].island and harbors_too_close(a, b):
                    first = f"{CELL_NAMES[a.cell]} {_EDGE_NAMES[a.edge]}"
                    second = f"{CELL_NAMES[b.cell]} {_EDGE_NAMES[b.edge]}"
                    notes.append(f"Harbors at {first} and {second} need more space on the same island.")
    return notes


def edited_payload(base: Board, layout: str = "", edits: str = "", *, layout_off: bool = False,
                   move: str | None = None, harbor: str | None = None, relocation: str | None = None,
                   focus: str | None = None, toggle: str | None = None, reset: bool = False,
                   priorities: tuple[int, ...] | None = None,
                   comparison: FocusComparison | None = None) -> dict:
    if sum(action is not None for action in (move, harbor, relocation, focus, toggle)) + reset > 1:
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
    latest_focus_index = None
    before_focus = None
    applied = []
    for index, change in enumerate(changes):
        if change.active and isinstance(change, (RebalanceChange, MainRebalance)):
            latest_focus_index, before_focus = index, tuple(tiles)
        applied.append(change.active and _apply(change, tiles, harbors))
    if any(action is not None for action in (move, harbor, relocation, focus)):
        if len(changes) >= _MAX_HISTORY:
            raise EditError("This board has reached the shareable edit history limit.")
        if focus is not None:
            levels = _parse_focus(focus)
            latest_focus_index, before_focus = len(changes), tuple(tiles)
            current = replace(base, tiles=before_focus, harbors=tuple(harbors))
            arrangement = rebalance_main(current, levels, Random(secrets.randbits(32)))
            addition = MainRebalance.between(levels, before_focus, arrangement)
        elif relocation is not None:
            addition = _parse_relocation(base, relocation)
        elif move is not None:
            addition = _parse_swap(base, move)
        else:
            addition = _parse_harbor(base, harbor)
        changed = _apply(addition, tiles, harbors, new=True)
        if not changed:
            raise EditError("That move wouldn't change the board. Pick a different destination.")
        changes.append(addition)
        applied.append(True)
    tile_tuple = tuple(tiles)
    balance, access = analyze_opening(tile_tuple, base.players)
    access_payload = {resource: asdict(value) for resource, value in access.items()}
    result = replace(base, tiles=tile_tuple, harbors=tuple(harbors), balance=balance)
    focus_payload = {}
    if priorities is not None:
        focus_payload = {
            "priorities": encode_focus(priorities),
            "opening_focus": dict(zip(BASICS, priorities)),
            "focus_notes": comparison_notes(comparison, balance, access, priorities),
        }
        if comparison is not None:
            focus_payload.update({
                "comparison": comparison.encode(),
                "before_opening_access": {resource: {"percent": percent}
                                          for resource, percent in zip(BASICS, comparison.access)},
            })
    if latest_focus_index is not None:
        latest_focus = changes[latest_focus_index]
        prior, prior_access = analyze_opening(before_focus, base.players)
        notes = focus_notes(prior, prior_access, balance, access, latest_focus.levels,
                            main_only=isinstance(latest_focus, MainRebalance))
        retained = not applied[latest_focus_index]
        if retained:
            notes.insert(0, "This saved rebalance has no effect with the current edits.")
        focus_payload.update({
            "opening_focus": dict(zip(BASICS, latest_focus.levels)),
            "before_opening_access": {resource: asdict(value) for resource, value in prior_access.items()},
            "focus_notes": notes,
            "rebalance_retained_layout": retained,
        })
    if not layout and not changes:
        return {
            **base.to_dict(), **focus_payload, "opening_access": access_payload,
            **({"balance_notes": _balance_notes(balance), "placement_notes": _placement_notes(base, base)}
               if priorities is not None else {}),
        }

    edit_string = "".join(change.encode() for change in changes)
    if len(edit_string) > _MAX_LOG_LENGTH:
        raise EditError("This board has reached the shareable edit history limit.")
    history = []
    if layout:
        history.append({"id": "layout", "label": "Imported terrain and token layout.", "active": not layout_off})
    history.extend({"id": str(i), "label": change.label(base), "active": change.active,
                    "effective": effective}
                   for i, (change, effective) in enumerate(zip(changes, applied)))
    return {
        **result.to_dict(),
        **focus_payload,
        **({"layout": layout, "layout_off": layout_off} if layout else {}),
        "edits": edit_string,
        "island_count": len(islands(tile.cell for tile in tile_tuple if tile.island is not None)),
        "opening_access": access_payload,
        "edit_history": history,
        "at_original": result.tiles == base.tiles and result.harbors == base.harbors,
        "original_balance": base.balance.to_dict(),
        "balance_notes": _balance_notes(result.balance),
        "placement_notes": _placement_notes(base, result),
    }
