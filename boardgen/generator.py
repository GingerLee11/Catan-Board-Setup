"""Bounded, seedable generator for live boards."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from random import Random

from .balance import Balance, score_board, score_production
from .scenario import (
    BOARD, BOARD_SET, DEFAULT_GOLD, GENERATOR_VERSION, HARBOR_INVENTORY, LEGACY_VERSION, MAIN,
    MAIN_INVENTORY, MAIN_SET, MAIN_TOKENS, NEIGHBORS, OUTER_CELLS, PIPS, SCENARIO,
    VERTICES, Coord, Harbor, Tile, outer_inventory,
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


def _harbor_edges(cells, land):
    return [(cell, i, sea) for cell in cells for i, sea in enumerate(NEIGHBORS[cell])
            if sea in BOARD_SET and sea not in land]


def _suggest_harbors(components: tuple[tuple[Coord, ...], ...], rng: Random,
                     terrain: dict[Coord, str] | None) -> tuple[Harbor, ...]:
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
            if terrain is None or _separate_specialties(types, [terrain[cell] for cell, _ in chosen]):
                return tuple(Harbor(cell, edge, kind) for (cell, edge), kind in zip(chosen, types))
    return ()


def _separate_specialties(types: list[str], coasts: list[str]) -> bool:
    """Swap matching types without introducing another match."""
    for i, coast in enumerate(coasts):
        if types[i] != coast:
            continue
        for j, other in enumerate(coasts):
            if types[j] != coast and types[i] != other:
                types[i], types[j] = types[j], types[i]
                break
        else:
            return False
    return True


def validate(tiles: tuple[Tile, ...], harbors: tuple[Harbor, ...], gold: int = DEFAULT_GOLD,
             version: int = GENERATOR_VERSION) -> None:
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
    if Counter(by_cell[cell].terrain for cell in MAIN) != MAIN_INVENTORY:
        raise ValueError("The central island terrain has the wrong inventory.")
    if (Counter(by_cell[cell].number for cell in MAIN) != MAIN_TOKENS
            or Counter(by_cell[cell].number for cell in land - MAIN_SET) != outer_tokens):
        raise ValueError("The number tokens do not match the island inventories.")
    if strict and any(t.terrain == "gold" and t.number in RARE for t in tiles):
        raise ValueError("Gold cannot have a 2 or 12 token.")
    if any(by_cell[c].number is not None or by_cell[c].island is not None for c in BOARD_SET - land):
        raise ValueError("Water cannot have a number token or island designation.")
    for cell in land:
        tile = by_cell[cell]
        for neighbor in NEIGHBORS[cell]:
            if neighbor in land:
                other = by_cell[neighbor]
                if tile.terrain == other.terrain or _conflict(tile.number, other.number):
                    raise ValueError("An adjacent land pair breaks a placement rule.")
    if any(not 4 <= sum(PIPS[by_cell[c].number] for c in group) <= 12
           for group in _make_groups(tuple(cell for cell in BOARD if cell in land))):
        raise ValueError("A three-land corner falls outside the pip limits.")
    if Counter(h.kind for h in harbors) != HARBOR_INVENTORY:
        raise ValueError("The harbor suggestions are incomplete.")
    used_vertices, used_water = set(), set()
    outer_ports = set()
    for harbor in harbors:
        if harbor.cell not in land or not 0 <= harbor.edge < 6:
            raise ValueError("A harbor is not attached to land.")
        if strict and harbor.kind == by_cell[harbor.cell].terrain:
            raise ValueError("A 2:1 harbor cannot match its coastal terrain.")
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
    if sum(h.cell in MAIN_SET for h in harbors) != 6 or len(outer_ports) != 3:
        raise ValueError("Use six central harbors and three distinct outer harbors.")


def generate_board(players: int, seed: int, gold: int = DEFAULT_GOLD,
                   version: int = GENERATOR_VERSION) -> Board:
    if type(players) is not int or players not in (5, 6):
        raise ValueError("Choose either five or six players.")
    if type(seed) is not int or not 0 <= seed <= MAX_SEED:
        raise ValueError("The seed must be a 32-bit unsigned integer.")
    outer_terrain, outer_tokens = outer_inventory(gold, version)
    strict = version != LEGACY_VERSION
    rng = Random(seed)
    best = None
    for attempt in range(2 * CANDIDATES):
        if attempt >= CANDIDATES and best is not None:
            break
        components = _walk_outer(rng, outer_terrain.total())
        if components is None:
            continue
        outer = tuple(cell for part in components for cell in part)
        main_terrain = _place(MAIN, MAIN_INVENTORY, rng)
        side_terrain = _place(outer, outer_terrain, rng)
        main_numbers = _place(MAIN, MAIN_TOKENS, rng, numbers=True)
        if not all((main_terrain, side_terrain, main_numbers)):
            continue
        terrain = main_terrain | side_terrain
        side_numbers = _place_outer_numbers(outer, terrain, main_numbers, outer_tokens, rng, strict=strict)
        if side_numbers is None:
            continue
        numbers = main_numbers | side_numbers
        ids = {cell: 0 for cell in MAIN}
        ids.update({cell: i for i, part in enumerate(components, 1) for cell in part})
        tiles = tuple(Tile(cell, terrain.get(cell, "sea"), numbers.get(cell), ids.get(cell)) for cell in BOARD)
        balance = score_board(tiles, players)
        if (balance.opening.low_roll_hits < MIN_OPENING_HITS
                or balance.opening.low_resources < MIN_OPENING_RESOURCES
                or balance.production.spread > MAX_PRODUCTION_SPREAD):
            continue
        harbors = _suggest_harbors(components, rng, terrain if strict else None)
        if not harbors:
            continue
        if best is None or balance.rank > best.balance.rank:
            best = Board(players, seed, tiles, harbors, balance, gold, version)

    if best is None:
        raise GenerationError("No valid board in this draw. Try New board to get another draw.")
    validate(best.tiles, best.harbors, gold, version)
    return best
