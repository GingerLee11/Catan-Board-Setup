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
5. Select **Edit board** to swap terrain or number tokens, move outer-island tiles, or move harbors. The map also supports arrow keys and Enter or Space to select hexes.
6. Open **Starting resource balance**, adjust the five priorities, and select **Rebalance**. Try raising lumber and wool to favor opening access for a seafaring game. Use **Set all even** to reset the sliders before applying another rebalance.

For a repeatable example, open [board 1729 with three gold tiles](http://127.0.0.1:8000/?players=6&board=1729&v=6&gold=3). Links include the player count, seed, gold count, and generator version. Older links still open their exact layouts with their original harbor rules.

### The scenario and balance rules

- All 70-position charts have 19 numbered hexes on the main island and a total of seven tiles of each basic terrain. The five outer islands use 2, 3, or 4 gold tiles with 33, 32, or 31 water positions respectively. Relative to three gold, two gold uses one fewer 11 token and four gold uses one extra 11. Gold never receives a 2 or 12 token on a new draw. The **Piece checklist** reflects the specific board.
- Each new draw has 11 harbors. Six cover the six directions around the central island, and each outer island gets one. Harbors on the same island do not sit on neighboring coast or water hexes. Harbors on different islands can be closer, though the generator prefers more space when it can. It first looks for a dock corner that touches two productive land tiles and prefers hosts without a 6 or 8. Among comparable choices it favors fewer pips on the host and at the two dock corners. There are six general 3:1 harbors and one 2:1 harbor for each basic resource, and a 2:1 harbor cannot sit on matching terrain. Robber, pirate, turn order, and other pieces follow your usual tabletop rules.
- Both starting pieces go on the central island. Cities are safe from the first barbarian attack. The first time **each player** settles **each outer island**, that player gets +2 VP on top of normal building points, even if another player settled there earlier.
- **Main island balance** shows how evenly the five basic resources produce on the 19 starting hexes. The gauge compares the strongest and weakest resource's dice-pip totals. The whole-board gauge makes the same comparison across all islands. Smaller gaps mean more even production.
- Opening balance runs 16 modeled drafts with the spacing rule and reverse-order city placement. It looks at the lower end of starts, combining the chance of any productive roll, resource variety, and the gap between seats. Two tiles with the same number count once for the chance of a productive roll. This is an estimate, not a promise about dice.
- Whole-board production adds dice pips for each basic resource, across every island. Gold is left out of the basic totals because it is flexible. **New board** tries multiple valid draws under a bounded search and prioritizes opening quality. It requires enough opening coverage and variety and caps the difference between the highest and lowest basic-resource totals at eight pips.

### Rebalance starting resources

The sliders are relative. Raising every resource equally is the same as setting them all to **Even**. Rebalance looks at both the starting settlement and city in the same modeled drafts as the opening score. It favors direct access to the chosen resources, especially from weaker starting pairs. A percentage is the share of pairs that can produce that resource on at least 3 of 36 dice outcomes. It is not a guarantee about a particular player's picks or rolls.

**Rebalance** rearranges the terrain and number tokens already on the main island. It preserves the map shape, the outer islands' layout and pieces, and the harbor locations.

The search checks tile and harbor placement, then favors the arrangements with the most productive rolls and resource variety at weaker starts. Your sliders guide resource access among similarly strong openings, alongside the main island's production gap. The whole-board gauge is available for reviewing the rest of the setup.

Each rebalance appears in **Edit history**, where you can undo or restore it. **Save** and **Share** keep the exact layout and priorities. Use **New board** to generate a different island layout.

### Editing and sharing

**Swap terrain** moves terrain and **Swap tokens** moves number tokens. Pick any two land hexes, even on different islands. **Move island tiles** moves an outer tile and its number token into a sea hex. The old spot becomes sea. Repeat the move to reshape or relocate an island. The editor updates the coast, moves any displaced harbors to available edges, and shows warnings when the island layout changes from the suggested setup.

In **Move harbors**, choose a harbor and then a coast edge facing a water hex on the map. Use the map markers or the dropdowns. Selecting occupied water trades the harbor positions. A harbor that lost its coast and has no available edge appears as unplaced in the harbor list.

Setup recommendations don't block edits. The editor shows balance changes and flags tradeoffs such as adjacent red tokens, a 2 or 12 on gold, or a 2:1 harbor that matches its coastal terrain. On new boards it also flags missing or clustered harbors, harbors without a two-tile settlement corner, and harbors hosted by a 6 or 8. Moves that don't fit the physical map, such as moving a harbor onto an inland edge, aren't applied.

**Edit history** shows every edit below the map. Undo or restore any entry independently. Later edits replay in order on the remaining layout. **Reset to original** turns off all edits but keeps them in the history so you can restore them individually. The top **Undo** button undoes the latest active edit.

**Save** and **Share** preserve the layout and its history without changing the original. Earlier links still open, and older edited links that only stored the final layout appear as a single imported entry. No server-side account or storage is needed.

This is a setup tool for one family scenario. It does not play the game or manage moves after setup.

## Host it for other players

The app is a single stateless Flask service. It serves the site and the Python generator from the same address. The included [Dockerfile](Dockerfile) runs it with Waitress and uses `/healthz` for container readiness. It listens on `0.0.0.0` inside the container and respects the host's `PORT`.

### Run the container

With Docker running, build and start it from the repository:

~~~sh
docker build -t catan-board-builder .
docker run --rm -p 127.0.0.1:8000:8000 catan-board-builder
~~~

Then open [http://127.0.0.1:8000](http://127.0.0.1:8000). To run on a host without Docker, install the same dependencies and run `python serve.py` with `BIND_HOST=0.0.0.0` and the appropriate `PORT` set in the host environment. For a public service, use your hosting provider's HTTPS endpoint or put a TLS reverse proxy in front of Waitress. Use the production entry point, not Flask's development server.

### Publish on Render

The included [Render Blueprint](render.yaml) defines one Docker web service. It starts with free compute, uses the root `Dockerfile`, and checks `/healthz` before sending traffic to the app. No application secrets, database, or persistent disk are needed.

1. Push `main` with `render.yaml` and the [GitHub Actions workflow](.github/workflows/ci.yml). In the repository's **Actions** tab, check that **Catan app checks** passes. It builds and tests the production container.
2. Sign in to the [Render Dashboard](https://dashboard.render.com/). Use **New → Blueprint**, authorize access to this GitHub repository, and select `main`. You can keep your source repository private.
3. Review the single free web service and select **Deploy Blueprint**. Render builds and starts the container and gives you a public HTTPS `onrender.com` address. You don't need to buy a domain. [Render Blueprint guide](https://render.com/docs/infrastructure-as-code)
4. Open the address and try **New board** and **Rebalance**. Use **Share** and open that link in a fresh tab or on another device to verify that it reproduces the same board. Share the live address with your players when it works.

The free service sleeps after 15 minutes without traffic and the next visit can take about a minute to wake it. Start there for occasional game nights. If you later want it to stay awake, choose a paid compute plan in `render.yaml`. [Free hosting limits](https://render.com/docs/free) · [Render pricing](https://render.com/pricing)

Later pushes to `main` deploy after CI passes. Player favorites and recent boards are local to each browser and site address. To move a favorite from localhost, use **Share**, keep the query string, replace the localhost address with the live address, then open and save it on the hosted site.

If you prefer a different provider, use a Python web service or container host. A static-only host cannot run the generator.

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
