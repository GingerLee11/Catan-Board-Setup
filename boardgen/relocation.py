"""Move outer land and keep harbor markers on usable coastlines."""

from dataclasses import replace

from .generator import islands
from .harbors import coastal_sites
from .scenario import Coord, Harbor, Tile


def relocate(tiles: list[Tile], harbors: list[Harbor], source: int, destination: int) -> None:
    old, new = tiles[source].cell, tiles[destination].cell
    tiles[destination] = replace(tiles[source], cell=new)
    tiles[source] = Tile(old, "sea", None, None)

    groups = islands(tile.cell for tile in tiles if tile.island not in (0, None))
    labels = {cell: index for index, group in enumerate(groups, 1) for cell in group}
    for index, tile in enumerate(tiles):
        if tile.cell in labels and tile.island != labels[tile.cell]:
            tiles[index] = replace(tile, island=labels[tile.cell])

    coast = {(site.cell, site.edge): site for group in coastal_sites(tuple(tiles)).values() for site in group}
    used_water = {coast[port.cell, port.edge].water for port in harbors if (port.cell, port.edge) in coast}
    by_cell = {tile.cell: tile for tile in tiles}
    for index, port in enumerate(harbors):
        if port.cell is None or (port.cell, port.edge) in coast:
            continue
        anchor = new if port.cell == old else port.cell
        island = by_cell[anchor].island
        site = min((site for site in coast.values() if site.water not in used_water),
                   key=lambda site: (site.cell != anchor, by_cell[site.cell].island != island,
                                     by_cell[site.cell].terrain == port.kind,
                                     _distance(site.cell, anchor), site.access_penalty, site.rank),
                   default=None)
        if site is None:
            harbors[index] = replace(port, cell=None, edge=None)
        else:
            harbors[index] = replace(port, cell=site.cell, edge=site.edge)
            used_water.add(site.water)


def _distance(a: Coord, b: Coord) -> int:
    dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
    return dy + max(0, (dx - dy) // 2)
