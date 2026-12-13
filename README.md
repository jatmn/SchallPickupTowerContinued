# Schall Pickup Tower Continued

This branch ports [Schallfalke’s original mod](https://mods.factorio.com/mod/SchallPickupTower) to Factorio 2.1.10 or later in the 2.1 series. It works with the base game and Space Age. The [original import](https://github.com/jatmn/SchallPickupTowerContinued/tree/f998c6e16c9fb1b1135ce62fde3284aff91a65e8) preserves the exact files from version 2.0.1.

## Install or upgrade

Download the mod ZIP from [GitHub Releases](https://github.com/jatmn/SchallPickupTowerContinued/releases) when available. Place the ZIP in your Factorio mods directory and enable **Schall Pickup Tower Continued**. Leave the archive zipped.

To build the current checkout, run

```sh
python3 tools/package.py
python3 tools/validate_package.py
```

The installable ZIP and `SHA256SUMS` are in `build/dist/`. Development packages with pending player notes preview the next patch. See the [release guide](docs/maintainers/releases.md) for the tagging and publishing process.

**Switching from Schall Pickup Tower**

Back up the save. Disable the original mod (`SchallPickupTower`) and enable Continued (`SchallPickupTowerContinued`) before loading the save. Keep the same highest-tier setting. The two mods are mutually exclusive because they share prototype names to preserve towers, inventories, recipes and research. A pickup in progress under the old mod ID restarts at the next powered scan.

On configuration changes it pairs existing chests with their hidden radars, recreates missing radars and removes orphaned tower radars. Unfinished pickups resume on ordinary save/load. Changing the mod configuration starts a fresh queue at the next powered scan.

## Using the towers

Power the tower and unload its chest as needed. Every tower collects loose items within a square on its own surface. The default highest tier is II. Enable tiers III and IV in startup settings.

| Tier | Distance from center on each axis | Full-power scan interval | Power |
| --- | ---: | ---: | ---: |
| I | 32 tiles | 30 s | 250 kW |
| II | 64 tiles | 60 s | 1 MW |
| III | 96 tiles | 90 s | 2.25 MW |
| IV | 128 tiles | 120 s | 4 MW |

An unwired tower takes whatever fits. With a circuit connection, the tower reads the combined red and green signals at the start of its pickup. Negative item signals request that exact quality. For example, a signal of −100 rare iron plates combined with 75 rare plates reported by the chest requests 25 more. A connected network with no outstanding requests stops pickup. The remaining items stay on the ground. This follows the [original circuit instructions](https://mods.factorio.com/mod/SchallPickupTower/faq) with separate requests for each quality.

## Performance

**Ground stacks per tick (all surfaces)** defaults to 256. Lower it to reduce per-tick work or raise it to empty large piles sooner. A ground stack can contain many items. The setting limits stacks examined, including rejected items, across the whole save. Chest capacity, power and scan intervals still apply.

A powered [sector scan](https://lua-api.factorio.com/latest/events.html#on_sector_scanned) queues the paired tower once. The worker rotates between towers, runs at most eight batches per tick, and unregisters itself when idle. It skips full chests and satisfied requests. [Filtered surface searches](https://lua-api.factorio.com/latest/classes/LuaSurface.html#find_entities_filtered) split crowded areas so rejected stacks cannot permanently hide later matches. A tower that runs out of time partway through a search resumes its list on the next turn. Only results larger than the full stack budget cause a split. At tile scale, an oversized result is consumed across ticks.

The engine handles [inventory transfers](https://lua-api.factorio.com/latest/classes/LuaInventory.html#transfer_from_stack), including special item data and partial fits. A request smaller than a stack uses the [amount-limited slot transfer](https://lua-api.factorio.com/latest/classes/LuaItemStack.html#transfer_stack) within the chest bar. Factorio added inventory transfers in 2.1.7 and fixed a ground-item crash in 2.1.10, the minimum supported version. See the 2.1.10 entry in Factorio’s bundled changelog.

### Five-planet benchmark

The [load scenario](tests/scenarios/load/control.lua) places 3,000 single iron plates and one powered tier I tower on each of Nauvis, Vulcanus, Fulgora, Gleba and Aquilo. All five radars finish together. Both versions collected all 15,000 plates. The port finished 61 ticks after the first scan, about 1.02 seconds at 60 UPS.

| Factorio 2.1.25 headless | Peak items moved in one tick | Median worst tick | Median mean tick |
| --- | ---: | ---: | ---: |
| Original 2.0.1 with only the Factorio version check adjusted | 15,000 | 52.462 ms | 0.569 ms |
| Continued with the default budget | 256 | 1.646 ms | 0.448 ms |

Measurements cover whole simulation updates on a Ryzen 9 6900HX with five 220-tick benchmark runs per version, seed 12345, starting at tick 1700. These are synthetic maps with no connected players. Factory size, other mods and hardware affect actual tick times. At 60 UPS the whole game has about 16.67 ms per tick.

## Verification

Run the scenarios with Factorio headless 2.1.24 or newer, which supports `--test-scenario`. The script uses a temporary mod directory. Omit the ZIP argument to test the checkout.

```sh
FACTORIO=/path/to/factorio/bin/x64/factorio tests/run.sh build/dist/*.zip
```

Tests cover the base game, five Space Age planets, all four tier settings, range boundaries, powered timing, overlapping towers, circuit limits, inventory bars, quality, spoilage, equipment, blueprints, cloning, cleanup, repeated teleports, cursor placement, range previews and pickups that share a tick.

To reproduce the timing measurement, enable the mod and the `tests` directory as a separate mod named `TowerTests`. Ensure the headless write directory contains a `saves/` folder. Start the `TowerTests/load` scenario on a local headless multiplayer instance with auto-pause disabled and seed 12345. The scenario saves `tower-load.zip` before pickup and `tower-mid.zip` during a multi-tick pickup. Stop the instance and use its mod directory for both commands.

```sh
factorio --benchmark /path/to/tower-load.zip --benchmark-ticks 220 --benchmark-runs 5
factorio --test-save /path/to/tower-mid.zip
```

## Credits

Original mod by Schallfalke, graphics credited to YuokiTani in the original changelog. Factorio 2.1 port by jatmn. The [original license](license.txt) is included. Permission for this port does not grant general permission to redistribute further modifications.

See [Contributing](CONTRIBUTING.md) for CI checks and attribution for the repository tooling.
