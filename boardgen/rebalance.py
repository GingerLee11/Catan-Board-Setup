"""Choose a full board redraw for relative starting resource priorities."""

from collections import Counter
from dataclasses import dataclass
from random import Random
import re

from .balance import Balance, ResourceAccess, analyze_opening
from .generator import (
    MAX_PRODUCTION_SPREAD, MIN_OPENING_HITS, MIN_OPENING_RESOURCES, Board,
    draw_tiles, generate_board, validate,
)
from .harbors import harbor_access_cost, suggest_spaced_harbors
from .scenario import BASICS, FULL_REDRAW_VERSION, MAIN_INVENTORY, MAIN_TOKENS, outer_inventory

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


def _rank(balance: Balance, access: dict[str, ResourceAccess], levels: tuple[int, ...]) -> tuple:
    lowest = min(levels)
    preference = sum((level - lowest) * (
        .75 * access[resource].percent + 25 * min(access[resource].low_pips, 6) / 6
    ) for resource, level in zip(BASICS, levels))
    weakest = min(sample.percent for sample in access.values())
    shortages = sum(max(0, 50 - sample.percent) for sample in access.values())
    quality = (balance.opening.score + .016 * weakest - .10 * balance.production.spread
               - .022 * balance.production.deviation - .15 * shortages)
    return round(quality + .09 * preference, 8), balance.rank


def generate_focused_board(players: int, seed: int, gold: int, levels: tuple[int, ...]) -> Board:
    """Choose the best whole-map draw. No candidate competes with the old map."""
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
        quality = _rank(balance, access, levels)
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


def comparison_notes(before: FocusComparison | None, after: Balance,
                     access: dict[str, ResourceAccess], levels: tuple[int, ...]) -> list[str]:
    notes = []
    roll_percent = round(100 * after.opening.low_roll_hits / 36)
    if before is not None:
        if before.roll_percent - roll_percent >= 3:
            notes.append(f"Lower-end opening roll coverage fell from {before.roll_percent}% to {roll_percent}%.")
        if after.production.spread - before.production_spread >= 2:
            notes.append(f"Whole-board production spread widened from {before.production_spread} to {after.production.spread} pips.")
    average = sum(levels) / len(levels)
    for index, (resource, level) in enumerate(zip(BASICS, levels)):
        current = access[resource].percent
        if before is not None and before.access[index] - current >= 10:
            notes.append(f"{_NAMES[resource]} access fell from {before.access[index]}% to {current}% of modeled starting pairs.")
        if level > average and current < 75:
            notes.append(f"{_NAMES[resource]} still has gaps. {100 - current}% of modeled starting pairs lack reliable direct access.")
    return notes


def focus_notes(before: Balance, before_access: dict[str, ResourceAccess], after: Balance,
                after_access: dict[str, ResourceAccess], levels: tuple[int, ...]) -> list[str]:
    """Comparison for saved rebalances created by the earlier fixed-map editor."""
    comparison = FocusComparison(
        round(100 * before.opening.low_roll_hits / 36), before.production.spread,
        tuple(before_access[resource].percent for resource in BASICS),
    )
    return comparison_notes(comparison, after, after_access, levels)
