"""Measure opening access and production on the main island and whole map."""

from dataclasses import asdict, dataclass
from random import Random

from .scenario import BASICS, BOARD, MAIN, PIPS, TOKENS, VERTICES, Tile

NUMBER_BITS = {number: 1 << i for i, number in enumerate(TOKENS)}
RESOURCE_BITS = {resource: 1 << i for i, resource in enumerate(BASICS)}
ROLL_WEIGHT = tuple(
    sum(PIPS[n] for n in TOKENS if NUMBER_BITS[n] & mask)
    for mask in range(1 << len(TOKENS))
)
DRAFT_SAMPLES = 16
ACCESS_PIPS = 3


def _geometry():
    sites = {}
    for cell in MAIN:
        for vertex in VERTICES[cell]:
            sites.setdefault(vertex, []).append(cell)
    indices = {site: i for i, site in enumerate(sites)}
    excluded = [1 << i for i in range(len(indices))]
    for cell in BOARD:
        vertices = VERTICES[cell]
        for i, start in enumerate(vertices):
            end = vertices[(i + 1) % 6]
            if start in indices and end in indices:
                ia, ib = indices[start], indices[end]
                excluded[ia] |= 1 << ib
                excluded[ib] |= 1 << ia
    return tuple(map(tuple, sites.values())), tuple(excluded)


START_SITES, START_BLOCKS = _geometry()


@dataclass(frozen=True, slots=True)
class Opening:
    # 20th percentile of the modeled paired starts, not a dice guarantee.
    low_roll_hits: int
    low_resources: int
    median_gap: int
    score: float
    drafts: int


@dataclass(frozen=True, slots=True)
class Production:
    pips: dict[str, int]
    spread: int
    deviation: float


@dataclass(frozen=True, slots=True)
class ResourceAccess:
    percent: int
    low_pips: int


@dataclass(frozen=True, slots=True)
class Balance:
    opening: Opening
    production: Production
    main_production: Production

    @property
    def rank(self) -> tuple[float, float, int]:
        return self.opening.score, -self.production.deviation, -self.production.spread

    def to_dict(self) -> dict:
        data = asdict(self)
        data["opening"]["roll_percent"] = round(self.opening.low_roll_hits * 100 / 36)
        return data


def _percentile(values: list[int], numerator: int, denominator: int) -> int:
    values = sorted(values)
    return values[(len(values) - 1) * numerator // denominator]


def score_production(terrain, numbers) -> Production:
    totals = dict.fromkeys(BASICS, 0)
    for cell, resource in terrain.items():
        if resource in totals:
            totals[resource] += PIPS[numbers[cell]]
    average = sum(totals.values()) / len(totals)
    return Production(totals, max(totals.values()) - min(totals.values()),
                      round(sum(abs(pips - average) for pips in totals.values()), 1))


def _opening_drafts(tiles: tuple[Tile, ...], players: int, drafts: int) -> tuple[Opening, list[tuple[int, int]]]:
    """Draft across real corners with spacing and reverse-order city picks.

    Count distinct rolls across both pieces once. Pips from every tile still
    count toward overall production, where duplicate numbers are not penalized.
    Fixed preference variation makes the opening score repeatable for comparisons.
    """
    by_cell = {tile.cell: tile for tile in tiles}
    sites = []
    for cells in START_SITES:
        rolls = resources = pips = 0
        for cell in cells:
            tile = by_cell[cell]
            rolls |= NUMBER_BITS[tile.number]
            # An edited board can have gold on the central island. Its token
            # counts for roll coverage, but gold isn't a fixed basic resource.
            resources |= RESOURCE_BITS.get(tile.terrain, 0)
            pips += PIPS[tile.number]
        sites.append((rolls, resources, pips))

    rng = Random(0xCA7A + players)
    hit_samples, resource_samples, gaps = [], [], []
    pairs = []
    for _ in range(drafts):
        blocked = 0
        settlements = []
        for _person in range(players):
            # Most picks favor reliable production and variety, but different
            # players prioritize different resources and don't break ties alike.
            preferred = 1 << rng.randrange(len(BASICS))
            options = (
                (ROLL_WEIGHT[rolls] + 2.0 * resources.bit_count() + .2 * pips
                 + 1.5 * bool(preferred & resources) + rng.random() * 4, i)
                for i, (rolls, resources, pips) in enumerate(sites)
                if not (blocked >> i) & 1
            )
            _, choice = max(options)
            blocked |= START_BLOCKS[choice]
            settlements.append((choice, preferred))

        round_hits = []
        for first, preferred in reversed(settlements):
            r0, b0, _ = sites[first]
            options = (
                (ROLL_WEIGHT[r0 | rolls] + 2.6 * (b0 | resources).bit_count()
                 + .20 * pips + 1.5 * bool(preferred & resources) + rng.random() * 4,
                 ROLL_WEIGHT[r0 | rolls], (b0 | resources).bit_count(), i)
                for i, (rolls, resources, pips) in enumerate(sites)
                if not (blocked >> i) & 1
            )
            _, hits, diversity, choice = max(options)
            blocked |= START_BLOCKS[choice]
            round_hits.append(hits)
            resource_samples.append(diversity)
            pairs.append((first, choice))
        hit_samples.extend(round_hits)
        gaps.append(max(round_hits) - min(round_hits))

    low_hits = _percentile(hit_samples, 1, 5)
    low_resources = _percentile(resource_samples, 1, 5)
    gap = _percentile(gaps, 1, 2)
    # Rank by the lower end of starts, diversity, and the typical seat gap.
    opening = Opening(low_hits, low_resources, gap, round(low_hits + 2 * low_resources - gap / 2, 1), drafts)
    return opening, pairs


def _balance(opening: Opening, tiles: tuple[Tile, ...]) -> Balance:
    terrain = {tile.cell: tile.terrain for tile in tiles}
    numbers = {tile.cell: tile.number for tile in tiles}
    main_terrain = {tile.cell: tile.terrain for tile in tiles if tile.island == 0}
    return Balance(opening, score_production(terrain, numbers), score_production(main_terrain, numbers))


def score_board(tiles: tuple[Tile, ...], players: int, drafts: int = DRAFT_SAMPLES) -> Balance:
    opening, _ = _opening_drafts(tiles, players, drafts)
    return _balance(opening, tiles)


def analyze_opening(tiles: tuple[Tile, ...], players: int) -> tuple[Balance, dict[str, ResourceAccess]]:
    """Score a board and measure direct access to each resource in the same drafts."""
    opening, pairs = _opening_drafts(tiles, players, DRAFT_SAMPLES)
    by_cell = {tile.cell: tile for tile in tiles}
    per_site = []
    for cells in START_SITES:
        masks = dict.fromkeys(BASICS, 0)
        for cell in cells:
            tile = by_cell[cell]
            if tile.terrain in masks:
                masks[tile.terrain] |= NUMBER_BITS[tile.number]
        per_site.append(masks)
    access = {}
    for resource in BASICS:
        pips = [ROLL_WEIGHT[per_site[a][resource] | per_site[b][resource]] for a, b in pairs]
        access[resource] = ResourceAccess(
            round(100 * sum(p >= ACCESS_PIPS for p in pips) / len(pips)),
            _percentile(pips, 1, 5),
        )
    return _balance(opening, tiles), access
