"""Place harbors on quieter settlement corners while serving every island."""

from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from random import Random

from .scenario import (
    BOARD_SET, EDGE_STEPS, HARBOR_INVENTORY, MAIN, MAIN_SET, NEIGHBORS, PIPS, SPACED_HARBORS_VERSION,
    VERTICES, Coord, Harbor, Tile, Vertex, harbor_inventory,
)

_CENTER = MAIN[len(MAIN) // 2]


@dataclass(frozen=True, slots=True)
class HarborSite:
    cell: Coord
    edge: int
    water: Coord
    vertices: tuple[Vertex, Vertex]
    pips: tuple[int, int]
    land_counts: tuple[int, int]
    host_number: int

    @property
    def rank(self) -> tuple[int, int]:
        # Neither settlement corner should already be especially strong.
        return max(self.pips), sum(self.pips)

    @property
    def access_penalty(self) -> tuple[bool, bool]:
        # At least one dock corner should let a settlement produce from two
        # tiles. A red token on the host is a separate concern from corner pips.
        return max(self.land_counts) < 2, self.host_number in (6, 8)


def coastal_sites(tiles: tuple[Tile, ...]) -> dict[int, list[HarborSite]]:
    water = {tile.cell for tile in tiles if tile.island is None}
    corner_pips: dict[Vertex, int] = defaultdict(int)
    corner_land: dict[Vertex, int] = defaultdict(int)
    for tile in tiles:
        if tile.number is not None:
            for vertex in VERTICES[tile.cell]:
                corner_pips[vertex] += PIPS[tile.number]
                corner_land[vertex] += 1

    sites: dict[int, list[HarborSite]] = defaultdict(list)
    for tile in tiles:
        if tile.island is None:
            continue
        for i, sea in enumerate(NEIGHBORS[tile.cell]):
            if sea in water:
                a, b = VERTICES[tile.cell][i], VERTICES[tile.cell][(i + 1) % 6]
                sites[tile.island].append(HarborSite(
                    tile.cell, i, sea, (a, b), (corner_pips[a], corner_pips[b]),
                    (corner_land[a], corner_land[b]), tile.number,
                ))
    return sites


def separate_specialties(types: list[str], coasts: list[str]) -> bool:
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


def _is_free(site: HarborSite, water: set[Coord], corners: set[Vertex]) -> bool:
    return site.water not in water and site.vertices[0] not in corners and site.vertices[1] not in corners


def suggest_harbors(tiles: tuple[Tile, ...], rng: Random) -> tuple[Harbor, ...]:
    """Version 3 placement. Keep the search and its randomness for old links."""
    by_island = coastal_sites(tiles)
    islands = sorted({tile.island for tile in tiles if tile.island is not None})
    if any(not by_island.get(island) for island in islands):
        return ()
    target = HARBOR_INVENTORY.total() - len(islands) + 1
    terrain = {tile.cell: tile.terrain for tile in tiles}
    outer = sorted(islands[1:], key=lambda island: len(by_island[island]))
    best = None
    # Start greedily at weak edges, then vary order and try nearby alternatives
    # so several harbors don't compete for the same sea hex or corner.
    for attempt in range(12):
        order = [*outer, 0]
        if attempt:
            rng.shuffle(order)
        chosen: list[tuple[int, HarborSite]] = []
        water: set[Coord] = set()
        corners: set[Vertex] = set()
        for island in order:
            count = target if island == 0 else 1
            options = sorted(by_island[island], key=lambda site: (
                site.rank[0] + (rng.randrange(4) if attempt else 0), site.rank[1], rng.random(),
            ))
            for site in options:
                if _is_free(site, water, corners):
                    chosen.append((island, site))
                    water.add(site.water)
                    corners.update(site.vertices)
                    count -= 1
                    if not count:
                        break
            if count:
                break
        if len(chosen) != HARBOR_INVENTORY.total():
            continue

        # Improve the completed layout without removing an island's coverage.
        for i, (island, site) in enumerate(chosen):
            water.remove(site.water)
            corners.difference_update(site.vertices)
            candidate = min((option for option in by_island[island] if _is_free(option, water, corners)),
                            key=lambda option: option.rank)
            if candidate.rank < site.rank:
                site = candidate
                chosen[i] = island, site
            water.add(site.water)
            corners.update(site.vertices)

        ranked = [site.rank for _, site in chosen]
        # First avoid one dominant harbor, then keep the overall coast weaker.
        rank = max(peak for peak, _ in ranked), sum(peak for peak, _ in ranked), sum(total for _, total in ranked)
        if best is None or rank < best[0]:
            types = list(HARBOR_INVENTORY.elements())
            rng.shuffle(types)
            if separate_specialties(types, [terrain[site.cell] for _, site in chosen]):
                best = rank, tuple(Harbor(site.cell, site.edge, kind) for (_, site), kind in zip(chosen, types))
    return best[1] if best else ()


def central_sector(cell: Coord, edge: int) -> int:
    """Assign the coastal edge's midpoint to a direction from the center."""
    sea = NEIGHBORS[cell][edge]
    x = cell[0] + sea[0] - 2 * _CENTER[0]
    y = cell[1] + sea[1] - 2 * _CENTER[1]
    # Doubled grid coordinates use different scales on the two axes. The
    # vertical scale squared is three times the horizontal scale squared.
    return max(range(6), key=lambda i: (x * EDGE_STEPS[i][0] + 3 * y * EDGE_STEPS[i][1], i == edge))


def _near(a: Coord, b: Coord) -> bool:
    return a == b or b in NEIGHBORS[a]


def harbors_too_close(a: Harbor, b: Harbor) -> bool:
    """Require a gap on both the coast and the sea side of an island."""
    return _near(a.cell, b.cell) or _near(NEIGHBORS[a.cell][a.edge], NEIGHBORS[b.cell][b.edge])


@lru_cache(maxsize=1)
def _central_layouts() -> tuple[tuple[tuple[Coord, int], ...], ...]:
    sectors: list[list[Harbor]] = [[] for _ in range(6)]
    for cell in MAIN:
        for edge, water in enumerate(NEIGHBORS[cell]):
            if water in BOARD_SET and water not in MAIN_SET:
                sectors[central_sector(cell, edge)].append(Harbor(cell, edge, "generic"))
    result = []

    def visit(chosen: tuple[Harbor, ...]) -> None:
        if len(chosen) == len(sectors):
            result.append(tuple((site.cell, site.edge) for site in chosen))
            return
        for site in sectors[len(chosen)]:
            if not any(harbors_too_close(site, prior) for prior in chosen):
                visit((*chosen, site))

    visit(())
    return tuple(result)


def _access_cost(sites: tuple[HarborSite, ...]) -> tuple[int, int]:
    penalties = [site.access_penalty for site in sites]
    return sum(isolated for isolated, _ in penalties), sum(red for _, red in penalties)


def harbor_access_cost(tiles: tuple[Tile, ...], harbors: tuple[Harbor, ...]) -> tuple[int, int]:
    lookup = {(site.cell, site.edge): site for edges in coastal_sites(tiles).values() for site in edges}
    return _access_cost(tuple(lookup[harbor.cell, harbor.edge] for harbor in harbors))


def _outer_for_layout(outer: list[list[HarborSite]], central: tuple[HarborSite, ...], *,
                      prefer_access: bool) -> tuple[HarborSite, ...] | None:
    """Find a distinct water hex on each outer island, favoring quiet coasts."""
    used = {site.water for site in central}
    groups = sorted(([site for site in group if site.water not in used] for group in outer), key=len)
    if not all(groups):
        return None

    def search(options: list[list[HarborSite]]) -> tuple[HarborSite, ...] | None:
        def visit(index: int) -> tuple[HarborSite, ...] | None:
            if index == len(options):
                return ()
            # With one harbor on this island, only the best eligible coast
            # edge facing a particular water hex matters.
            def rank(site: HarborSite) -> tuple:
                crowded = sum(n in used for n in NEIGHBORS[site.water])
                peak, total = site.rank
                if prefer_access:
                    return (*site.access_penalty, 2 * peak + crowded, PIPS[site.host_number], total)
                return peak + 3 * crowded, total

            candidates = sorted((site for site in options[index] if site.water not in used), key=rank)
            tried = set()
            for site in candidates:
                if site.water in tried:
                    continue
                tried.add(site.water)
                used.add(site.water)
                rest = visit(index + 1)
                used.remove(site.water)
                if rest is not None:
                    return (site, *rest)
            return None
        return visit(0)

    if prefer_access:
        ideal = [[site for site in group if not any(site.access_penalty)] for group in groups]
        if all(ideal):
            found = search(sorted(ideal, key=len))
            if found is not None:
                return found
        joints = [[site for site in group if not site.access_penalty[0]] for group in groups]
        if all(joints):
            found = search(sorted(joints, key=len))
            if found is not None:
                return found
    return search(groups)


def suggest_spaced_harbors(tiles: tuple[Tile, ...], rng: Random, *, prefer_access: bool = False) -> tuple[Harbor, ...]:
    by_island = coastal_sites(tiles)
    islands = sorted({tile.island for tile in tiles if tile.island is not None})
    if any(not by_island.get(island) for island in islands):
        return ()
    center = {(site.cell, site.edge): site for site in by_island[0]}
    outer = [by_island[island] for island in islands if island != 0]
    patterns = [tuple(center[edge] for edge in pattern)
                for pattern in _central_layouts() if all(edge in center for edge in pattern)]
    rng.shuffle(patterns)  # Keep otherwise equal layouts seedable and varied.
    patterns.sort(key=lambda pattern: (
        *(_access_cost(pattern) if prefer_access else ()),
        max(site.rank[0] for site in pattern), sum(site.rank[0] for site in pattern),
        sum(site.rank[1] for site in pattern),
    ))
    theoretical = None
    if prefer_access and patterns:
        # Lower bound without water conflicts between islands.
        cheapest_outer = tuple(min(group, key=lambda site: site.access_penalty) for group in outer)
        theoretical = _access_cost((*patterns[0], *cheapest_outer))

    best = None
    for index, pattern in enumerate(patterns):
        if index >= 24 and best is not None and (not prefer_access or best[0][:2] == theoretical or index >= 72):
            break
        outside = _outer_for_layout(outer, pattern, prefer_access=prefer_access)
        if outside is None:
            continue
        chosen = (*pattern, *outside)
        peaks = [site.rank[0] for site in chosen]
        crowded = sum(b.water in NEIGHBORS[a.water] for i, a in enumerate(chosen) for b in chosen[i + 1:])
        if prefer_access:
            rank = (*_access_cost(chosen), max(peaks), 2 * sum(peaks) + crowded,
                    sum(PIPS[site.host_number] for site in chosen), crowded,
                    sum(site.rank[1] for site in chosen))
        else:
            rank = (max(peaks), sum(peaks) + 3 * crowded, crowded, sum(site.rank[1] for site in chosen))
        if best is None or rank < best[0]:
            best = rank, chosen
    if best is None:
        return ()

    terrain = {tile.cell: tile.terrain for tile in tiles}
    types = list(harbor_inventory(SPACED_HARBORS_VERSION).elements())
    rng.shuffle(types)
    chosen = best[1]
    if not separate_specialties(types, [terrain[site.cell] for site in chosen]):
        return ()
    return tuple(Harbor(site.cell, site.edge, kind) for site, kind in zip(chosen, types))
