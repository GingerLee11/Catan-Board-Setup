"""Physical layout and piece inventory for the family's 5–6 player map."""

from collections import Counter
from dataclasses import dataclass
from typing import TypeAlias

Coord: TypeAlias = tuple[int, int]
Vertex: TypeAlias = tuple[int, int]

SCENARIO = "center-island"
LEGACY_VERSION = 1
HARBOR_COVERAGE_VERSION = 3
SPACED_HARBORS_VERSION = 4
ACCESSIBLE_HARBORS_VERSION = 5
FULL_REDRAW_VERSION = 6
GENERATOR_VERSION = FULL_REDRAW_VERSION
SUPPORTED_VERSIONS = (LEGACY_VERSION, 2, HARBOR_COVERAGE_VERSION, SPACED_HARBORS_VERSION,
                      ACCESSIBLE_HARBORS_VERSION, FULL_REDRAW_VERSION)
DEFAULT_GOLD = 3
GOLD_COUNTS = (2, 3, 4)
BOARD_ROWS = 9
BASICS = ("brick", "wood", "ore", "grain", "sheep")
TERRAIN = {
    "brick": "Brick hills",
    "wood": "Lumber forest",
    "ore": "Ore mountains",
    "grain": "Grain fields",
    "sheep": "Wool pasture",
    "gold": "Gold fields",
    "sea": "Sea",
}

# The legacy script inventoried 71 pieces for 70 cells. Keep one gold in the box.
LAND_INVENTORY = Counter({**dict.fromkeys(BASICS, 7), "gold": 3})
MAIN_INVENTORY = Counter(dict(zip(BASICS, (4, 4, 3, 4, 4))))
OUTER_INVENTORY = LAND_INVENTORY - MAIN_INVENTORY
SEA_COUNT = 32
TOKENS = (2, 3, 4, 5, 6, 8, 9, 10, 11, 12)
PIPS = {number: 6 - abs(7 - number) for number in TOKENS}
MAIN_TOKENS = Counter(dict(zip(TOKENS, (1, 2, 2, 2, 3, 2, 2, 2, 2, 1))))
OUTER_TOKENS = Counter(dict(zip(TOKENS, (1, 2, 2, 3, 1, 2, 3, 2, 2, 1))))
HARBOR_INVENTORY = Counter({"generic": 4, **dict.fromkeys(BASICS, 1)})
GOLD_SWAP_TOKEN = 11


def harbor_inventory(version: int) -> Counter:
    extra = 2 if version >= SPACED_HARBORS_VERSION else 0
    return HARBOR_INVENTORY + Counter(generic=extra)


def outer_inventory(gold: int, version: int) -> tuple[Counter, Counter]:
    if type(version) is not int or version not in SUPPORTED_VERSIONS:
        raise ValueError("This board link is from a generator version that is not available.")
    if type(gold) is not int or gold not in GOLD_COUNTS:
        raise ValueError("Choose two, three, or four gold tiles.")
    if version == LEGACY_VERSION and gold != DEFAULT_GOLD:
        raise ValueError("Original board links always use three gold tiles.")
    terrain = OUTER_INVENTORY.copy()
    tokens = OUTER_TOKENS.copy()
    terrain["gold"] = gold
    tokens[GOLD_SWAP_TOKEN] += gold - DEFAULT_GOLD
    return terrain, tokens

# Doubled horizontal coordinates, in the same orientation as the console map.
BOARD = tuple(
    (x, y) for y in range(BOARD_ROWS)
    for x in range(abs(4 - y), 19 - abs(4 - y), 2)
)
BOARD_SET = frozenset(BOARD)
MAIN = tuple(
    (x, y) for y in range(2, 7)
    for x in range(4 + abs(4 - y), 13 - abs(4 - y), 2)
)
MAIN_SET = frozenset(MAIN)
FRAME_SEA = frozenset(((0, 4), (18, 4)))
EDGE_STEPS = ((1, -1), (2, 0), (1, 1), (-1, 1), (-2, 0), (-1, -1))
CORNER_STEPS = ((0, -2), (1, -1), (1, 1), (0, 2), (-1, 1), (-1, -1))


def neighbors(cell: Coord) -> tuple[Coord, ...]:
    x, y = cell
    return tuple((x + dx, y + dy) for dx, dy in EDGE_STEPS)


def corners(cell: Coord) -> tuple[Vertex, ...]:
    x, y = cell
    return tuple((x + dx, 3 * y + dy) for dx, dy in CORNER_STEPS)


NEIGHBORS = {cell: neighbors(cell) for cell in BOARD}
VERTICES = {cell: corners(cell) for cell in BOARD}
BUFFER = {neighbor for cell in MAIN for neighbor in NEIGHBORS[cell]}
OUTER_CELLS = tuple(cell for cell in BOARD if cell not in BUFFER | MAIN_SET | FRAME_SEA)
ROW_COLUMNS = {cell: (x - abs(4 - y)) // 2 + 1 for cell in BOARD for x, y in (cell,)}
CELL_NAMES = {cell: f"{chr(65 + cell[1])}{ROW_COLUMNS[cell]}" for cell in BOARD}

HOUSE_RULES = (
    ("Start on the central island", "Place both your starting settlement and your starting city on the outlined central island."),
    ("First attack is a warning", "No cities are destroyed on the first barbarian attack. Normal city-loss rules apply from the second attack onward."),
    ("Earn +2 VP per new island", "The first time you settle each outer island, add 2 VP to the normal building points (1 for a settlement, 2 for a city). The bonus is per player, even if someone else got there first. Upgrading later does not award it again."),
)


@dataclass(frozen=True, slots=True)
class Tile:
    cell: Coord
    terrain: str
    number: int | None
    island: int | None

    @property
    def location(self) -> str:
        return CELL_NAMES[self.cell]

    def to_dict(self) -> dict:
        x, y = self.cell
        return {
            "x": x, "y": y, "location": self.location,
            "terrain": self.terrain, "number": self.number, "island": self.island,
        }


@dataclass(frozen=True, slots=True)
class Harbor:
    cell: Coord | None
    edge: int | None
    kind: str

    def to_dict(self) -> dict:
        x, y = self.cell if self.cell is not None else (None, None)
        return {"x": x, "y": y, "edge": self.edge, "kind": self.kind}
