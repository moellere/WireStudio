# Contributing to wirestudio

This file is the working bar for changes that touch the studio's
output. Conventions for prose, comments, and architecture live in
[`CLAUDE.md`](CLAUDE.md); this file is the *substantive* bar — what
"working" means for the things the studio produces.

## Priorities

Roughly ordered by how much they decide whether the studio is useful
at all:

1. **YAML production correctness.** Whatever the studio emits has to
   round-trip through upstream `esphome config`. This is the
   non-negotiable bar.
2. **Wiring schema correctness.** Generated schematics (SKiDL → KiCad)
   open in KiCad and the nets are right. Pin solver picks legal pins.
   Compatibility checker catches the issues it claims to (boot strap,
   ADC2/WiFi, voltage, locked-pin).
3. **Enclosure suggestions.** Parametric `.scad` printable + search
   relay returns relevant community models. Lower bar than (1) and (2)
   — a wrong enclosure is a 3D-print iteration, not a bricked device.
4. **PCB layout.** Shipped: board emit, Freerouting autoroute and DRC
   are gated in CI (`pcb-route`). It ranks below the three above; a
   regression there outranks new PCB surface.

## The YAML gate

Every PR runs `.github/workflows/esphome-config.yml`, which:

1. Installs the pinned ESPHome (currently `==2026.12.3`).
2. For every `wirestudio/examples/*.json`, renders YAML through
   `wirestudio.generate.yaml_gen` and runs `esphome config <file>` against
   it.
3. Fails the merge if any example doesn't validate.

This is the canonical proof that the studio's output is real, not
plausible-looking text. **Do not merge a change that breaks this
gate.** It's the gate the project can be judged by from the outside.

### Running the gate locally

```sh
pip install -e .[dev]
pip install 'esphome==2026.12.3'
python scripts/check_examples.py            # all examples
python scripts/check_examples.py garage-motion oled    # just these two
python scripts/check_examples.py --keep     # leave generated YAML on disk
```

On Debian/Ubuntu hosts the system `python3-setuptools` ships patched in a
way that breaks ESPHome's pinned `paho-mqtt` source build. If `pip install
esphome` fails on the `paho-mqtt` wheel, drop into a fresh venv first:
`python -m venv .venv && source .venv/bin/activate`. The CI workflow uses
`actions/setup-python@v7`, which sidesteps this.

### Adding a new component or board

1. Add the `wirestudio/library/components/<id>.yaml` (or
   `wirestudio/library/boards/<id>.yaml`)
   entry.
2. Add or update at least one `wirestudio/examples/*.json` that exercises it.
3. Add the matching golden under `tests/golden/`.
4. Run `python scripts/check_examples.py` locally. Fix anything that
   fails before opening a PR.
5. The CI gate is the bar — your component is "supported" only when
   an example using it round-trips through `esphome config`. If the
   component doesn't have an example yet, it isn't supported, even
   if the YAML template "looks right."
6. The `--strict` coverage gate (`python scripts/coverage_matrix.py
   --strict`, also wired into CI) refuses the merge if a new library
   entry lands without an example unless you explicitly add it to
   `scripts/coverage_baseline.yaml`. When you close a gap by adding
   an example, also remove the id from the baseline — the gate fails
   on stale entries too.
7. The same gate holds the other frameworks to one reason per missing
   block. A component without a `circuitpython:` or `micropython:`
   block, or one the tasmota / lorawan target cannot use, needs an
   entry in `scripts/framework_baseline.yaml` that starts with
   `deferred:`, `no driver upstream` or `no meaning on this framework`.
   Write the block, delete the entry; the gate fails on a stale entry
   or a reason outside those three.

### When the gate fails

Read the tail output the script prints. Common causes:

- **Schema rejection.** ESPHome added/renamed a key between releases.
  Either fix the template to emit the new shape, or pin to the
  prior minor and document the constraint.
- **Missing required key.** ESPHome enforces required keys per
  platform (e.g., `address` on `bme280_i2c`). Surface it in the
  component's `params_schema` so the design-time form catches it.
- **Wrong pin format.** ESPHome accepts `GPIO13` or `13` for ESP32
  but the expander-pin block has different requirements. The
  `_pins_for` helper in `wirestudio/generate/yaml_gen.py` is the right
  place to extend.
- **Stub secrets rejected.** `esphome config` validates the api
  encryption key as base64. The script already writes a 32-byte
  zero-base64 stub; if a new component introduces a new `!secret`
  reference, extend `_stub_value` in `scripts/check_examples.py`.

### Pre-push hook (recommended)

Run the same gate before any push leaves your machine. One-time
setup:

```sh
pip install pre-commit
pre-commit install --hook-type pre-push
```

After that, `git push` will run
`python scripts/check_examples.py` automatically and abort the push
if the gate fails. The hook also runs `ruff` at commit time. Skip a
single push with `git push --no-verify` when iterating on a WIP
feature branch.

The pre-commit config lives at `.pre-commit-config.yaml`. Same
`esphome==2026.12.3` install applies; same Debian-host venv
caveat above applies if the install trips on `paho-mqtt`.

### Bumping the pinned ESPHome

The pin is one file, `scripts/esphome_version.txt`; every workflow that
installs the pinned ESPHome reads it. The weekly
[`esphome-absorb`](.github/workflows/esphome-absorb.yml) workflow moves
it: it runs every bundled example on the newest release and, when they
all validate, opens a pull request with the new pin, the support table,
the integration names in `wirestudio/generate/esphome_integrations.txt`
and drafts of the parts the release added. When an example fails, the
run fails, names it, and leaves the pin alone.

By hand, with the release you want installed (Python 3.12 from ESPHome
2026.7 on):

```sh
python scripts/esphome_absorb.py --write             # pin and drafts
python scripts/esphome_absorb.py --write --limit 0   # skip the backlog
python scripts/esphome_absorb.py --only vl53l1x      # print one draft
```

See "Absorbed components" in [`docs/library.md`](docs/library.md) for
what a draft is and how to finish one.

The [`esphome-matrix`](.github/workflows/esphome-matrix.yml) workflow
(scheduled + manual) runs the example gate across the pin, the stables
since, and the floor the support table claims, and charges each failure
to the library components ESPHome's error names. Its `table` job writes
the merged result to the job summary and the `esphome-support`
artifact. It sweeps the releases that have a file in
`scripts/esphome_support/`; add one to sweep another.

To refresh the committed table, download the sweep's
`esphome-support-<version>` artifacts into `scripts/esphome_support/`
(one JSON per release) and run `python scripts/esphome_support.py`,
which rewrites `docs/esphome-support.md`; `tests/test_esphome_support.py`
holds the table to those files. Delete a release's file to stop sweeping
it.

### Refreshing the image constraints

`constraints.txt` pins every package the runtime image resolves, and the
Dockerfile installs with `pip install -c constraints.txt .`. Without it
`pyproject.toml` carries lower bounds only, so two images built weeks
apart get different versions of everything — including transitive
packages nothing in `pyproject.toml` names. That is how staging and prod
ended up on different `httpx2` minors, a dependency that arrived with
mcp 2.x and that no wirestudio code imports.

It is *not* a lockfile: it caps versions, it does not resolve or install
them. Constraints only apply to packages pip is already pulling in, so
entries for the `lorawan` extra sit inert in the base image.

To move it:

```sh
# from a clean venv built off pyproject, or an image you trust
python -m pip freeze | grep -viE '^wirestudio==|^-e |@ file://' | sort
```

Paste the result under the header, run the suite, and commit it on its
own. The point of the file is that it moves when someone decides it
should — bundling a refresh into an unrelated PR hides a dependency
change inside a diff nobody is reading for that.

Generate it against the image's Python (3.11), not whatever is on your
machine — pins that resolve on 3.13 may have no 3.11 wheel.

The [`constraints`](.github/workflows/constraints.yml) gate installs
under the pins on 3.11 and fails if anything reached the environment
unpinned — which is what happens when a dependency is added to
`pyproject.toml` and the file is not refreshed. Run it yourself with:

```sh
pip install -c constraints.txt .
python scripts/check_constraints.py
```

It checks one direction only. Every installed package must be pinned;
the reverse is not required, because the file is generated from the
`-full` image and carries pins for `platformio` and the extras that a
base install never touches. A constraint on a package pip is not
installing is inert.

### Nightly compile smoke

`.github/workflows/esphome-compile.yml` runs `esphome compile`
(not just `config`) against one representative example
(`garage-motion` by default) every night at 11:00 UTC, plus on
manual dispatch. It catches things `esphome config` can't:

- a new PlatformIO toolchain release breaks the build
- a new ESPHome release accepts our YAML but its codegen breaks
- a `python:3.11-slim` security update knocks out a build dep

Compile is slow (cold-cache: ~10min; warm: ~3min) and the failures
are upstream churn rather than contributor churn, so it's
intentionally gated to weekly + manual rather than running on
every PR. To trigger an ad-hoc compile against a specific example,
use the **Run workflow** button on the workflow's Actions tab and
pass the example stem as input.

To run the same compile-smoke locally:

```sh
python scripts/check_examples.py --compile garage-motion
```

(First-time toolchain pull will take several minutes.)

## The schematic gate

`.github/workflows/kicad-schematic.yml` runs `scripts/check_schematics.py`
against the pinned upstream KiCad symbol libraries. For every
`examples/*.json` it renders the SKiDL script, executes it against the
real symbol set, and emits a netlist — failing the PR if any
component/board `kicad:` block references a symbol that doesn't exist or
maps a connected pin role to a pin the symbol lacks. This is the
**Verified** bar for the schematic: not "the emitted Python parses" but
"it builds a netlist against KiCad's own symbols."

`.github/workflows/kicad-render.yml` carries representative examples
through `kicad-cli` on real KiCad 8, first to an SVG and then through
`scripts/check_erc.py`, which runs `kicad-cli sch erc` on the rendered
schematic. Every violation type ERC reports must be listed in
`scripts/erc_baseline.yaml` with the reason the generator cannot avoid
it, and an entry no example raises any more fails the run, so a change
that lets ERC pass a class of violation must also remove it from the
baseline. A new violation type means the generator or a library
`kicad:` block is wiring something wrong; fix that before reaching for
the baseline.

`tests/test_kicad.py` covers the emitter's structure (well-formed
Python, expected nets, pin-map application) without needing KiCad;
`tests/test_schematics_gate.py` mirrors the netlist gate and skips
unless `KICAD8_SYMBOL_DIR` points at a `kicad-symbols` checkout.

### Running the schematic gate locally

```sh
pip install --no-deps skidl graphviz simp_sexp
git clone --depth 1 --branch 8.0.0 \
    https://gitlab.com/kicad/libraries/kicad-symbols.git
export KICAD8_SYMBOL_DIR=$PWD/kicad-symbols
python scripts/check_schematics.py            # all examples
python scripts/check_schematics.py garage-motion
```

### `kicad:` mapping rules

When adding or editing a component/board, its `kicad:` block must
netlist:

- **Real symbol where one exists.** Map `symbol_lib` / `symbol` to the
  actual upstream KiCad symbol, and give `pin_map` an entry for every
  role whose name differs from the symbol's pin (e.g. `VCC: VDD`,
  `GND: VSS`, `CS: "~{CS}"`). Run the gate; SKiDL names the offending
  pin if you miss one.
- **Generic header otherwise.** KiCad ships no symbol for most sensor /
  module breakouts. Map those to `Connector_Generic:Conn_01x0N` (N = pin
  count) with `value:` set to the real part name. The generator binds
  generic-connector pins positionally by the order of `electrical.pins`,
  so no `pin_map` is needed — but every connected role must be declared
  in `electrical.pins`.
- **Boards** map to the onboard module/MCU symbol (e.g. an ESP32 DevKitC
  to `RF_Module:ESP32-WROOM-32`); board pins float in the schematic, so
  only the symbol needs to resolve.

When you bump `KICAD_SYMBOLS_REF` in the workflow, expect symbol renames
across the major version and re-run the gate.

## The enclosure gate

`.github/workflows/enclosure-render.yml` runs `scripts/check_enclosures.py`,
which renders every enclosure-capable board's `.scad` through real
OpenSCAD and fails the PR unless it produces a non-empty, manifold
(closed, non-self-intersecting) solid. This is the **Verified** bar for
enclosures: not "the `.scad` parses" but "it renders to a printable
solid." The geometry is board-driven (from the board's `enclosure:`
block), so the gate walks boards, not examples.

```sh
sudo apt-get install -y openscad
python scripts/check_enclosures.py            # all enclosure boards
python scripts/check_enclosures.py wemos-d1-mini
```

When you add an `enclosure:` block to a board, run the gate — OpenSCAD
will reject self-intersecting standoffs or port cutouts that breach a
wall. `tests/test_enclosure_gate.py` mirrors it and skips when
`openscad` is absent.

## Tests

```sh
python -m pytest          # ~2200 cases, several minutes
python -m ruff check .    # lint
cd web && npx vitest run  # vitest + jsdom
```

Goldens in `tests/golden/` are pinned. When the generator output
legitimately changes, regenerate them in the same PR as the code
change:

```sh
for f in wirestudio/examples/*.json; do
    name=$(basename "$f" .json)
    python -m wirestudio.generate "$f" \
        --out-yaml "tests/golden/${name}.yaml" \
        --out-ascii "tests/golden/${name}.txt"
done
```

## Web UI

The UI follows the `wirestudio` design system
(https://claude.ai/artifact/757SNFzUieMBwgzSLb2p24): its README is the
reference for color, type, spacing and voice, and each shared component
in `web/src/components/ui.tsx` has a card there. Two rules hold it to
the code:

- Colors, shadows and fonts come from `web/design/tokens.json`. Change a
  value there and run `npm run theme` in `web/`; never edit the
  generated blocks in `web/src/index.css`. CI fails when they drift.
- Reuse the primitives in `ui.tsx` (`Button`, `Section`, `ListRow`,
  `Notice`, `Chip`, ...) before writing new markup for the same job.

`python scripts/check_ui_themes.py` (after `npm run build` in `web/` and
`pip install playwright && python -m playwright install chromium`)
loads an example in both themes, checks the tokens resolve and nothing
logs an error, and writes screenshots to `ui-screenshots/`. CI runs it
as the `ui-themes` job.

## Quick checklist before opening a PR

- [ ] `python -m pytest` passes.
- [ ] `python -m ruff check .` passes.
- [ ] `python scripts/check_examples.py` passes against the pinned
      ESPHome (or the pre-push hook ran on `git push`).
- [ ] `python scripts/check_schematics.py` passes against the pinned
      KiCad symbols (if you touched a `kicad:` block or added a part).
- [ ] `python scripts/check_enclosures.py` passes (if you touched a
      board's `enclosure:` block).
- [ ] If you added or changed a library entry, an example uses it.
- [ ] If a golden changed, the regenerated golden is in the same diff.
- [ ] Your CHANGELOG entry went under an *existing* heading if
      `[Unreleased]` already has one — `python scripts/check_changelog.py`
      fails on a second `### Fixed` rather than leaving it to be merged
      by hand at release time.
- [ ] If you bumped the ESPHome pin, all three pin sites (config
      workflow, compile workflow, README) moved together.
