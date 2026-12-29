"""Apply opening priorities and replay earlier whole-board draws."""

from collections import Counter
from dataclasses import dataclass, replace
from random import Random
import re

from .balance import Balance, Opening, Production, ResourceAccess, analyze_opening
from .generator import (
    MAX_PRODUCTION_SPREAD, MIN_OPENING_HITS, MIN_OPENING_RESOURCES, Board,
    _place, draw_tiles, generate_board, tile_warnings, validate,
)
from .harbors import harbor_access_cost, suggest_spaced_harbors
from .scenario import BASICS, FULL_REDRAW_VERSION, MAIN, MAIN_INVENTORY, MAIN_TOKENS, Tile, outer_inventory

_DRAWS = 112
_NAMES = dict(zip(BASICS, ("Brick", "Lumber", "Ore", "Grain", "Wool")))


def decode_focus(code: str) -> tuple[int, ...]:
    if not re.fullmatch(r"[0-4]{5}", code):
        raise ValueError("Choose a priority from −2 to +2 for each of the five resources.")
    return tuple(int(digit) - 2 for digit in code)


def encode_focus(levels: tuple[int, ...]) -> str:
    return "".join(str(level + 2) for level in levels)


@dataclass(frozen=True, slots=True)
class FocusComparison:
    roll_percent: int
    production_spread: int
    access: tuple[int, ...]

    def encode(self) -> str:
        return "".join(f"{value:03d}" for value in (self.roll_percent, self.production_spread, *self.access))

    @classmethod
    def from_payload(cls, board: dict) -> "FocusComparison":
        return cls(
            board["balance"]["opening"]["roll_percent"],
            board["balance"]["production"]["spread"],
            tuple(board["opening_access"][resource]["percent"] for resource in BASICS),
        )

    @classmethod
    def decode(cls, code: str) -> "FocusComparison":
        if not re.fullmatch(r"[0-9]{21}", code):
            raise ValueError("This board link has an invalid opening comparison.")
        roll, spread, *access = (int(code[i:i + 3]) for i in range(0, len(code), 3))
        if roll > 100 or spread > 35 or any(percent > 100 for percent in access):
            raise ValueError("This board link has an invalid opening comparison.")
        return cls(roll, spread, tuple(access))


def _varied_pool(baseline: Counter, total: Counter, rng: Random, *, floor: int = 0) -> Counter:
    """Allow pieces to move between islands while retaining the physical set."""
    pool = baseline.copy()
    for _ in range(rng.randrange(4)):
        give = rng.choice([piece for piece in baseline if pool[piece] > floor])
        take = rng.choice([piece for piece in baseline if piece != give and pool[piece] < total[piece]])
        pool[give] -= 1
        pool[take] += 1
    return pool


def _favored_access(access: dict[str, ResourceAccess], weights: tuple[int, ...]) -> float:
    return sum(weight * (
        .75 * access[resource].percent + 25 * min(access[resource].low_pips, 6) / 6
    ) for resource, weight in zip(BASICS, weights))


def _opening_quality(opening: Opening, production: Production, access: dict[str, ResourceAccess]) -> float:
    weakest = min(sample.percent for sample in access.values())
    shortages = sum(max(0, 50 - sample.percent) for sample in access.values())
    return (opening.score + .016 * weakest - .10 * production.spread
            - .022 * production.deviation - .15 * shortages)


def _legacy_rank(balance: Balance, access: dict[str, ResourceAccess], levels: tuple[int, ...]) -> tuple:
    lowest = min(levels)
    preference = _favored_access(access, tuple(level - lowest for level in levels))
    quality = _opening_quality(balance.opening, balance.production, access)
    return round(quality + .09 * preference, 8), balance.rank


def generate_focused_board(players: int, seed: int, gold: int, levels: tuple[int, ...]) -> Board:
    """Replay version 6 links recorded by the whole-map rebalance."""
    version = FULL_REDRAW_VERSION
    outer_terrain, outer_tokens = outer_inventory(gold, version)
    terrain_inventory = MAIN_INVENTORY + outer_terrain
    token_inventory = MAIN_TOKENS + outer_tokens
    rng = Random(seed)
    best = None
    best_rank = None
    for attempt in range(_DRAWS):
        if attempt % 4 == 0:
            starting_terrain, starting_tokens = MAIN_INVENTORY, MAIN_TOKENS
        else:
            starting_terrain = _varied_pool(MAIN_INVENTORY, terrain_inventory, rng, floor=2)
            starting_tokens = _varied_pool(MAIN_TOKENS, token_inventory, rng)
        draw = draw_tiles(rng, starting_terrain, terrain_inventory - starting_terrain,
                          starting_tokens, token_inventory - starting_tokens, strict=True)
        if draw is None:
            continue
        tiles, _, _ = draw
        balance, access = analyze_opening(tiles, players)
        normal = (balance.opening.low_roll_hits >= MIN_OPENING_HITS
                  and balance.opening.low_resources >= MIN_OPENING_RESOURCES
                  and balance.production.spread <= MAX_PRODUCTION_SPREAD)
        quality = _legacy_rank(balance, access, levels)
        if best_rank is not None and (normal, 0, 0, *quality) <= best_rank:
            continue
        # Harbor work depends on the ranking, but the candidate map stream
        # should stay the same when changing only the priority mix.
        harbors = suggest_spaced_harbors(tiles, Random((seed << 16) | attempt), prefer_access=True)
        if not harbors:
            continue
        isolated, red = harbor_access_cost(tiles, harbors)
        rank = (normal, -isolated, -red, *quality)
        if best_rank is None or rank > best_rank:
            best = Board(players, seed, tiles, harbors, balance, gold, version)
            best_rank = rank
    if best is None:
        # Still make a new board if the focused search couldn't place all the
        # pieces. Its actual fit is reported with the same access warnings.
        return generate_board(players, seed, gold, version)
    validate(best.tiles, best.harbors, gold, version, variable_start=True)
    return best


def rebalance_main(board: Board, levels: tuple[int, ...], rng: Random) -> tuple[Tile, ...]:
    """Rearrange the main island for reliable rolls and varied starts."""
    indices = [i for i, tile in enumerate(board.tiles) if tile.island == 0]
    start = tuple(board.tiles[i] for i in indices)
    terrain_pool = Counter(tile.terrain for tile in start)
    number_pool = Counter(tile.number for tile in start)
    start_ports = [port for port in board.harbors if port.cell in MAIN]
    lowest = min(levels)
    weights = tuple(level - lowest for level in levels)
    # Use a weighted average so raising several sliders together still
    # measures their relative importance within an equally reliable opening.
    priority_strength = .08 * max(weights) / max(1, sum(weights))
    tiles = list(board.tiles)
    best = board.tiles
    best_rank = None
    for _ in range(_DRAWS):
        terrain = _place(MAIN, terrain_pool, rng)
        if terrain is None:
            # An edited inventory may make the placement rules impossible to
            # satisfy together. Compare those layouts using the same warnings.
            terrain = dict(zip(MAIN, rng.sample(list(terrain_pool.elements()), len(MAIN))))
        gold = frozenset(cell for cell in MAIN if terrain[cell] == "gold")
        numbers = _place(MAIN, number_pool, rng, numbers=True, no_rare=gold)
        if numbers is None:
            numbers = dict(zip(MAIN, rng.sample(list(number_pool.elements()), len(MAIN))))
        for index, tile in zip(indices, start):
            tiles[index] = replace(tile, terrain=terrain[tile.cell], number=numbers[tile.cell])
        candidate = tuple(tiles)
        if candidate == board.tiles:
            continue
        balance, access = analyze_opening(candidate, board.players)
        opening, production = balance.opening, balance.main_production
        # Keep placement checks for tiles along the coast too. Warnings
        # confined to the outer islands are identical for every candidate.
        warnings = sum(1 for _ in tile_warnings(candidate))
        matches = sum(port.kind == terrain[port.cell] for port in start_ports)
        red_ports = sum(numbers[port.cell] in (6, 8) for port in start_ports)
        normal = opening.low_roll_hits >= MIN_OPENING_HITS and opening.low_resources >= MIN_OPENING_RESOURCES
        quality = _opening_quality(opening, production, access)
        preference = priority_strength * _favored_access(access, weights)
        rank = (-sum(numbers[cell] in (2, 12) for cell in gold), -warnings - matches,
                normal, opening.low_roll_hits, opening.low_resources,
                round(quality + preference - .25 * red_ports, 8), -production.spread, -production.deviation)
        if best_rank is None or rank > best_rank:
            best, best_rank = candidate, rank
    return best


def comparison_notes(before: FocusComparison | None, after: Balance,
                     access: dict[str, ResourceAccess], levels: tuple[int, ...], *, main_only: bool = False) -> list[str]:
    notes = []
    roll_percent = round(100 * after.opening.low_roll_hits / 36)
    if before is not None:
        if before.roll_percent - roll_percent >= 3:
            notes.append(f"Lower-end opening roll coverage fell from {before.roll_percent}% to {roll_percent}%.")
        spread = after.main_production.spread if main_only else after.production.spread
        if spread - before.production_spread >= 2:
            area = "Main island" if main_only else "Whole-board"
            notes.append(f"{area} production spread widened from {before.production_spread} to {spread} pips.")
    average = sum(levels) / len(levels)
    for index, (resource, level) in enumerate(zip(BASICS, levels)):
        current = access[resource].percent
        if before is not None and before.access[index] - current >= 10:
            notes.append(f"{_NAMES[resource]} access fell from {before.access[index]}% to {current}% of modeled starting pairs.")
        if level > average and current < 75:
            notes.append(f"{_NAMES[resource]} still has gaps. {100 - current}% of modeled starting pairs lack reliable direct access.")
    return notes


def focus_notes(before: Balance, before_access: dict[str, ResourceAccess], after: Balance,
                after_access: dict[str, ResourceAccess], levels: tuple[int, ...], *, main_only: bool = False) -> list[str]:
    """Compare a rebalance with the layout it started from."""
    production = before.main_production if main_only else before.production
    comparison = FocusComparison(
        round(100 * before.opening.low_roll_hits / 36), production.spread,
        tuple(before_access[resource].percent for resource in BASICS),
    )
    return comparison_notes(comparison, after, after_access, levels, main_only=main_only)
