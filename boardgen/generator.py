"""Bounded, seedable generator for live boards."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from random import Random

from .balance import Balance, score_board, score_production
from .harbors import (
    central_sector, harbor_access_cost, harbors_too_close, separate_specialties,
    suggest_harbors, suggest_spaced_harbors,
)
from .scenario import (
    ACCESSIBLE_HARBORS_VERSION, BOARD, BOARD_SET, CELL_NAMES, DEFAULT_GOLD, GENERATOR_VERSION, HARBOR_COVERAGE_VERSION,
    HARBOR_INVENTORY, LEGACY_VERSION, MAIN,
    MAIN_INVENTORY, MAIN_SET, MAIN_TOKENS, NEIGHBORS, OUTER_CELLS, PIPS, SCENARIO, SPACED_HARBORS_VERSION,
    VERTICES, Coord, Harbor, Tile, harbor_inventory, outer_inventory,
)

MAX_SEED = 2**32 - 1
CANDIDATES = 18
MIN_OPENING_HITS = 17
MIN_OPENING_RESOURCES = 4
MAX_PRODUCTION_SPREAD = 8
RED = frozenset((6, 8))
RARE = frozenset((2, 12))


class GenerationError(Exception):
    """No valid candidate was found within the generation budget."""


@dataclass(frozen=True, slots=True)
class Board:
    players: int
    seed: int
    tiles: tuple[Tile, ...]
    harbors: tuple[Harbor, ...]
    balance: Balance
    gold: int
    version: int

    def to_dict(self) -> dict:
        return {
            "scenario": SCENARIO, "version": self.version, "players": self.players, "gold": self.gold,
            "seed": self.seed, "tiles": [tile.to_dict() for tile in self.tiles],
            "harbors": [harbor.to_dict() for harbor in self.harbors], "balance": self.balance.to_dict(),
        }


def islands(cells) -> tuple[tuple[Coord, ...], ...]:
    remaining = set(cells)
    components = []
    while remaining:
        start = min(remaining, key=lambda cell: (cell[1], cell[0]))
        remaining.remove(start)
        component = [start]
        for cell in component:
            for neighbor in NEIGHBORS[cell]:
                if neighbor in remaining:
                    remaining.remove(neighbor)
                    component.append(neighbor)
        components.append(tuple(component))
    return tuple(components)


def _walk_outer(rng: Random, land_count: int):
    # A water ring and two sea anchors are already excluded. Draw live land
    # positions, then keep only charts with five distinct, non-singleton islands.
    for _ in range(240):
        components = islands(rng.sample(OUTER_CELLS, land_count))
        if len(components) == 5 and all(2 <= len(part) <= 7 for part in components):
            return components
    return None


def _make_groups(cells: tuple[Coord, ...]):
    by_vertex = defaultdict(list)
    for cell in cells:
        for vertex in VERTICES[cell]:
            by_vertex[vertex].append(cell)
    return tuple(tuple(group) for group in by_vertex.values() if len(group) == 3)


def _conflict(a: int, b: int) -> bool:
    return a == b or (a in RED and b in RED) or (a in RARE and b in RARE)


def _place(cells: tuple[Coord, ...], inventory: Counter, rng: Random, numbers=False,
           no_rare: frozenset[Coord] = frozenset()):
    """Search a shuffled ordering with a fixed cap on backtracking work."""
    remaining = inventory.copy()
    placed = {}
    cell_set = set(cells)
    around = {cell: tuple(n for n in NEIGHBORS[cell] if n in cell_set) for cell in cells}
    triangles = defaultdict(list)
    if numbers:
        for group in _make_groups(cells):
            for cell in group:
                triangles[cell].append(tuple(other for other in group if other != cell))

    shuffled = list(cells)
    rng.shuffle(shuffled)
    order = []
    selected = set()
    while shuffled:
        cell = max(shuffled, key=lambda c: len(around[c]) + 3 * sum(n in selected for n in around[c]))
        order.append(cell)
        selected.add(cell)
        shuffled.remove(cell)

    def safe(cell, item):
        if not numbers:
            return all(placed.get(n) != item for n in around[cell])
        if item in RARE and cell in no_rare:
            return False
        if any(_conflict(item, placed[n]) for n in around[cell] if n in placed):
            return False
        return all(
            4 <= PIPS[item] + PIPS[placed[a]] + PIPS[placed[b]] <= 12
            for a, b in triangles[cell] if a in placed and b in placed
        )

    steps = 0

    def visit(index):
        nonlocal steps
        steps += 1
        if index == len(order):
            return True
        if steps >= 1200:
            return False
        cell = order[index]
        items = list(remaining.elements())
        rng.shuffle(items)
        for item in dict.fromkeys(items):
            if safe(cell, item):
                placed[cell] = item
                remaining[item] -= 1
                if visit(index + 1):
                    return True
                remaining[item] += 1
                del placed[cell]
                if steps >= 1200:
                    return False
        return False

    return placed if visit(0) else None


def _place_outer_numbers(outer, terrain, main_numbers, inventory, rng, *, strict):
    # The outer islands don't affect any starting sites. Try a few placements
    # there to improve whole-board production without compromising the opening.
    no_rare = frozenset(cell for cell in outer if strict and terrain[cell] == "gold")
    best = None
    for _ in range(4):
        side_numbers = _place(outer, inventory, rng, numbers=True, no_rare=no_rare)
        if side_numbers is None:
            continue
        production = score_production(terrain, main_numbers | side_numbers)
        rank = production.spread, production.deviation
        if best is None or rank < best[0]:
            best = rank, side_numbers
        if production.spread <= 5:
            break
    return best[1] if best else None


def draw_tiles(rng: Random, central_terrain: Counter, outer_terrain: Counter,
               central_tokens: Counter, outer_tokens: Counter, *, strict: bool):
    components = _walk_outer(rng, outer_terrain.total())
    if components is None:
        return None
    outer = tuple(cell for part in components for cell in part)
    main_terrain = _place(MAIN, central_terrain, rng)
    side_terrain = _place(outer, outer_terrain, rng)
    main_numbers = _place(MAIN, central_tokens, rng, numbers=True)
    if not all((main_terrain, side_terrain, main_numbers)):
        return None
    terrain = main_terrain | side_terrain
    side_numbers = _place_outer_numbers(outer, terrain, main_numbers, outer_tokens, rng, strict=strict)
    if side_numbers is None:
        return None
    numbers = main_numbers | side_numbers
    ids = {cell: 0 for cell in MAIN}
    ids.update({cell: i for i, part in enumerate(components, 1) for cell in part})
    tiles = tuple(Tile(cell, terrain.get(cell, "sea"), numbers.get(cell), ids.get(cell)) for cell in BOARD)
    return tiles, components, terrain


def _harbor_edges(cells, land):
    return [(cell, i, sea) for cell in cells for i, sea in enumerate(NEIGHBORS[cell])
            if sea in BOARD_SET and sea not in land]


def _original_harbors(components: tuple[tuple[Coord, ...], ...], rng: Random,
                      terrain: dict[Coord, str] | None) -> tuple[Harbor, ...]:
    """Retain original randomness and harbor order for older saved links."""
    land = MAIN_SET | {cell for component in components for cell in component}
    main_coast = _harbor_edges(MAIN, land)
    other_coasts = [_harbor_edges(part, land) for part in components]
    for _ in range(10):
        chosen = []
        used_vertices = set()
        used_water = set()

        def add_from(coast, count):
            options = list(coast)
            rng.shuffle(options)
            for cell, edge, sea in options:
                vertices = (VERTICES[cell][edge], VERTICES[cell][(edge + 1) % 6])
                if sea not in used_water and not any(v in used_vertices for v in vertices):
                    used_water.add(sea)
                    used_vertices.update(vertices)
                    chosen.append((cell, edge))
                    count -= 1
                    if count == 0:
                        return True
            return False

        if add_from(main_coast, 6) and all(add_from(coast, 1) for coast in rng.sample(other_coasts, 3)):
            types = list(HARBOR_INVENTORY.elements())
            rng.shuffle(types)
            if terrain is None or separate_specialties(types, [terrain[cell] for cell, _ in chosen]):
                return tuple(Harbor(cell, edge, kind) for (cell, edge), kind in zip(chosen, types))
    return ()


def tile_warnings(tiles: tuple[Tile, ...], *, strict: bool = True):
    """Evaluate tile placement rules without changing the board."""
    land = {tile.cell: tile for tile in tiles if tile.terrain != "sea"}
    if strict:
        for tile in land.values():
            if tile.terrain == "gold" and tile.number in RARE:
                yield f"Gold at {tile.location} has a {tile.number} token and will rarely produce."
    for cell, tile in land.items():
        for neighbor in NEIGHBORS[cell]:
            if neighbor not in land or (neighbor[1], neighbor[0]) <= (cell[1], cell[0]):
                continue
            other = land[neighbor]
            pair = f"{tile.location} and {other.location}"
            if tile.terrain == other.terrain:
                yield f"{pair} put matching terrain side by side."
            if tile.number == other.number:
                yield f"{pair} put matching numbers side by side."
            elif tile.number in RED and other.number in RED:
                yield f"{pair} put red 6/8 tokens side by side."
            elif tile.number in RARE and other.number in RARE:
                yield f"{pair} put rare 2/12 tokens side by side."
    for group in _make_groups(tuple(land)):
        total = sum(PIPS[land[c].number] for c in group)
        if not 4 <= total <= 12:
            names = ", ".join(CELL_NAMES[c] for c in group)
            yield f"The corner shared by {names} has {total} pips, outside the recommended 4–12."


def validate(tiles: tuple[Tile, ...], harbors: tuple[Harbor, ...], gold: int = DEFAULT_GOLD,
             version: int = GENERATOR_VERSION, *, variable_start: bool = False) -> None:
    """Reject incomplete or physically inconsistent results before serving them."""
    outer_terrain, outer_tokens = outer_inventory(gold, version)
    land_inventory = MAIN_INVENTORY + outer_terrain
    strict = version != LEGACY_VERSION
    by_cell = {tile.cell: tile for tile in tiles}
    if len(tiles) != len(BOARD) or by_cell.keys() != BOARD_SET:
        raise ValueError("The chart must have every hex exactly once.")
    if Counter(tile.terrain for tile in tiles) != land_inventory + Counter(sea=len(BOARD) - land_inventory.total()):
        raise ValueError("The chart does not match the terrain inventory.")
    land = {tile.cell for tile in tiles if tile.terrain != "sea"}
    if len(islands(land - MAIN_SET)) != 5 or not (land - MAIN_SET).issubset(OUTER_CELLS):
        raise ValueError("The chart must have five separated outer islands.")
    if {t.cell for t in tiles if t.island == 0} != MAIN_SET:
        raise ValueError("The central island has changed shape.")
    for index, component in enumerate(islands(land - MAIN_SET), 1):
        if not 2 <= len(component) <= 7 or any(by_cell[cell].island != index for cell in component):
            raise ValueError("An outer island's assigned identity is incorrect.")
    main_terrain = Counter(by_cell[cell].terrain for cell in MAIN)
    main_numbers = Counter(by_cell[cell].number for cell in MAIN)
    outer_numbers = Counter(by_cell[cell].number for cell in land - MAIN_SET)
    if variable_start:
        if main_terrain.keys() != MAIN_INVENTORY.keys():
            raise ValueError("The central island must include every basic terrain type.")
        if main_numbers + outer_numbers != MAIN_TOKENS + outer_tokens:
            raise ValueError("The number tokens do not match the board inventory.")
    else:
        if main_terrain != MAIN_INVENTORY:
            raise ValueError("The central island terrain has the wrong inventory.")
        if main_numbers != MAIN_TOKENS or outer_numbers != outer_tokens:
            raise ValueError("The number tokens do not match the island inventories.")
    if any(by_cell[c].number is not None or by_cell[c].island is not None for c in BOARD_SET - land):
        raise ValueError("Water cannot have a number token or island designation.")
    warning = next(tile_warnings(tiles, strict=strict), None)
    if warning:
        raise ValueError(warning)
    if Counter(h.kind for h in harbors) != harbor_inventory(version):
        raise ValueError("The harbor suggestions are incomplete.")
    used_vertices, used_water = set(), set()
    outer_ports = set()
    for harbor in harbors:
        if harbor.cell not in land or harbor.edge is None or not 0 <= harbor.edge < 6:
            raise ValueError("A harbor is not attached to land.")
        if strict and harbor.kind == by_cell[harbor.cell].terrain:
            raise ValueError(f"A 2:1 harbor cannot match its coastal terrain ({CELL_NAMES[harbor.cell]}).")
        sea = NEIGHBORS[harbor.cell][harbor.edge]
        if sea not in BOARD_SET or sea in land or sea in used_water:
            raise ValueError("Each harbor must have an unobstructed, separate water hex.")
        vertices = {VERTICES[harbor.cell][harbor.edge], VERTICES[harbor.cell][(harbor.edge + 1) % 6]}
        if used_vertices & vertices:
            raise ValueError("Two harbors share a settlement corner.")
        used_vertices.update(vertices)
        used_water.add(sea)
        if by_cell[harbor.cell].island != 0:
            outer_ports.add(by_cell[harbor.cell].island)
    if version >= HARBOR_COVERAGE_VERSION:
        served = {by_cell[harbor.cell].island for harbor in harbors}
        if served != {tile.island for tile in tiles if tile.island is not None}:
            raise ValueError("Every island needs a harbor.")
    elif sum(h.cell in MAIN_SET for h in harbors) != 6 or len(outer_ports) != 3:
        raise ValueError("Use six central harbors and three distinct outer harbors.")
    if version >= SPACED_HARBORS_VERSION:
        central = {central_sector(h.cell, h.edge) for h in harbors if h.cell in MAIN_SET}
        if central != set(range(6)):
            raise ValueError("The central island needs a harbor in each direction.")
        for i, a in enumerate(harbors):
            if any(by_cell[a.cell].island == by_cell[b.cell].island and harbors_too_close(a, b)
                   for b in harbors[i + 1:]):
                raise ValueError("Keep at least one hex of space between harbors on the same island.")


def generate_board(players: int, seed: int, gold: int = DEFAULT_GOLD,
                   version: int = GENERATOR_VERSION) -> Board:
    if type(players) is not int or players not in (5, 6):
        raise ValueError("Choose either five or six players.")
    if type(seed) is not int or not 0 <= seed <= MAX_SEED:
        raise ValueError("The seed must be a 32-bit unsigned integer.")
    outer_terrain, outer_tokens = outer_inventory(gold, version)
    strict = version != LEGACY_VERSION
    prefer_access = version >= ACCESSIBLE_HARBORS_VERSION
    rng = Random(seed)
    best = None
    best_rank = None
    for attempt in range(2 * CANDIDATES):
        satisfactory = best_rank is not None and (not prefer_access or best_rank[:2] == (0, 0))
        if attempt >= CANDIDATES and satisfactory:
            break
        draw = draw_tiles(rng, MAIN_INVENTORY, outer_terrain, MAIN_TOKENS, outer_tokens, strict=strict)
        if draw is None:
            continue
        tiles, components, terrain = draw
        balance = score_board(tiles, players)
        if (balance.opening.low_roll_hits < MIN_OPENING_HITS
                or balance.opening.low_resources < MIN_OPENING_RESOURCES
                or balance.production.spread > MAX_PRODUCTION_SPREAD):
            continue
        if version >= HARBOR_COVERAGE_VERSION:
            if satisfactory and balance.rank <= best.balance.rank:
                continue
            if version >= SPACED_HARBORS_VERSION:
                harbors = suggest_spaced_harbors(tiles, rng, prefer_access=prefer_access)
            else:
                harbors = suggest_harbors(tiles, rng)
        else:
            harbors = _original_harbors(components, rng, terrain if strict else None)
        if not harbors:
            continue
        # Keep the original opening and production minimums. Within those
        # boards, prefer a full set of accessible, non-red harbors.
        rank = balance.rank
        if prefer_access:
            isolated, red = harbor_access_cost(tiles, harbors)
            rank = (-isolated, -red, *rank)
        if best_rank is None or rank > best_rank:
            best = Board(players, seed, tiles, harbors, balance, gold, version)
            best_rank = rank

    if best is None:
        raise GenerationError("No valid board in this draw. Try New board to get another draw.")
    validate(best.tiles, best.harbors, gold, version)
    return best
