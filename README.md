# Catan Board Builder

Generate a fresh setup for a physical game of **5–6 player CATAN with Seafarers and Cities & Knights**. The first scenario uses the family's centered 19-hex main island from [the original console script](five_six_player_seafarers_5_3_main_island_center.py). Each draw generates new terrain, tokens, five outer islands, and coastal harbor suggestions. The board, not a text grid, is the setup guide.

## Run it locally

Use Python 3.10 or later. The container uses Python 3.13. No Node, database, paid services, or account setup is needed to run the app.

On Windows PowerShell, run these from the repository folder:

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe serve.py
~~~

On macOS or Linux:

~~~sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python serve.py
~~~

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). Leave the terminal running while you use it and press Ctrl+C to stop. If the environment is already installed, run only the last command.

### Try the MVP

1. Select **5** or **6** players and set the **Gold tiles** slider to 2, 3, or 4. Changing a setting draws a new board. Use **New board** to draw again with the same settings. Both the terrain and the outer island shapes can change, while the central shape stays fixed.
2. Use **Terrain** to lay out the hexes and **Numbers** to place the tokens. Turn on coordinates to identify a hex by row and position, or use the zoom buttons on a phone. Tap a hex or harbor to see its details.
3. Use **Full board** to place the suggested harbors. Try **Share** in a second tab on the same host, or **Print** for a landscape copy with house rules. A link from a local server works only on that computer, unless you host the app or serve it on your network.
4. Select **Previous** to revisit an earlier draw or **Save** to keep a favorite. **My boards** lists saved boards and the last 25 distinct boards you opened or generated. This library persists in the same browser on the same site. Use **Share** if you want to move a board to another device or keep a copy outside the browser.

For a repeatable example, open [board 1729 with three gold tiles](http://127.0.0.1:8000/?players=6&board=1729&v=2&gold=3). Links include the player count, seed, gold count, and generator version. Original version 1 links still open their exact layouts with the original rules.

### The scenario and balance rules

- All 70-position charts have 19 numbered hexes on the main island and a total of seven tiles of each basic terrain. The five outer islands use 2, 3, or 4 gold tiles with 33, 32, or 31 water positions respectively. Relative to three gold, two gold uses one fewer 11 token and four gold uses one extra 11. Gold never receives a 2 or 12 token on a new draw. The **Piece checklist** reflects the specific board.
- Nine suggested harbors are included. Six face the central island, and three face different outer islands. The suggestions use four general 3:1 harbors and one 2:1 harbor for each basic resource. A 2:1 harbor cannot sit on a matching terrain tile on a new draw. Robber, pirate, turn order, and other pieces follow your usual tabletop rules.
- Both starting pieces go on the central island. Cities are safe from the first barbarian attack. The first time **each player** settles **each outer island**, that player gets +2 VP on top of normal building points, even if another player settled there earlier.
- Opening balance runs 16 modeled drafts with the spacing rule and reverse-order city placement. It looks at the lower end of starts, combining the chance of any productive roll, resource variety, and the gap between seats. Two tiles with the same number count once for the chance of a productive roll. This is an estimate, not a promise about dice.
- Whole-board production adds dice pips for each basic resource, across every island. Gold is left out of the basic totals because it is flexible. The generator tries multiple valid draws under a bounded search and prioritizes opening quality. It requires enough opening coverage and variety and caps the difference between the highest and lowest basic-resource totals at eight pips.

This is a setup tool for one family scenario. Other scenarios and editing tiles or tokens with live balance feedback are not in this MVP.

## Host it for other players

The app is a single stateless Flask service. It serves the site and the Python generator from the same address. The included [Dockerfile](Dockerfile) runs it with Waitress and uses `/healthz` for container readiness. It listens on `0.0.0.0` inside the container and respects the host's `PORT`.

### Run the container

With Docker running, build and start it from the repository:

~~~sh
docker build -t catan-board-builder .
docker run --rm -p 127.0.0.1:8000:8000 catan-board-builder
~~~

Then open [http://127.0.0.1:8000](http://127.0.0.1:8000). To run on a host without Docker, install the same dependencies and run `python serve.py` with `BIND_HOST=0.0.0.0` and the appropriate `PORT` set in the host environment. For a public service, use your hosting provider's HTTPS endpoint or put a TLS reverse proxy in front of Waitress. Use the production entry point, not Flask's development server.

### Deploy on Render as an example

1. Push this repository to the Git host you want to deploy from.
2. In [Render's Docker web service setup](https://render.com/docs/docker), connect the repository, select **Docker**, and use the root `Dockerfile`. No build or start override is needed.
3. Set the health check path to `/healthz`. No database, disk, or secrets are required.
4. Once the service is healthy, open its HTTPS address. Share links now point to that hosted service. If you choose a [free instance](https://render.com/docs/free), it can sleep when idle, so the first visit before game night may take longer.

A static-only host can't run the Python generator. Use a Python web service or container host. This repository includes the deployment setup, not a provisioned hosting account.

## Develop and verify

~~~sh
python -m unittest discover -v
~~~

Run that in the installed environment or use `.venv\Scripts\python.exe` or `.venv/bin/python` in place of `python`. The tests cover inventories, geometry, placement constraints, multiple seeds, opening and whole-board scoring, and the API. The original console scripts remain separate.

For an optional browser smoke test, install Playwright into the development environment. The example below uses a locally installed Edge browser. Use `--channel chrome` for Chrome, or install Playwright's Chromium with `python -m playwright install chromium` and omit the channel.

~~~sh
python -m pip install playwright
python scripts/smoke_browser.py --channel msedge --artifacts .preview
~~~

The browser check starts a temporary local server, exercises the desktop and phone layouts, and can save screenshots and a print preview. Playwright isn't a production dependency.

| Path | Purpose |
| --- | --- |
| `boardgen/` | Scenario geometry, inventory checks, seed-based generation, and balance scoring |
| `app.py` | Flask routes for `/`, `/api/boards`, and `/healthz` |
| `templates/` and `static/` | Responsive setup page, SVG terrain art, and interactions |
| `serve.py` and `Dockerfile` | Local and production entry points |
