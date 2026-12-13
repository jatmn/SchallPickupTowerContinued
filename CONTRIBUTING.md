# Contributing

Use a Conventional Commit subject for commits and PR titles, such as `fix: respect the tower inventory bar`. Keep gameplay changes compatible with existing saves, the base game and Space Age. Add a [player note](changelog/unreleased/README.md) for gameplay, compatibility or installation changes. Leave version bumps and tags to the [release workflow](docs/maintainers/releases.md).

## Validation before commits and PR updates

Run the common checks and **one** of the two sections below from the repository root. Choose by the `name` in the checkout's `info.json`, just as [CI](.github/workflows/ci.yml) does. CI selects jobs from the full diff and reports a single required **CI result**.

### Common checks

CI uses Lua 5.2, Python 3.12, Ruff 0.17.3 and actionlint 1.7.12. Run the checks that apply to your changes.

```sh
git diff --check
ruff check tools
actionlint
python3 tools/test_ci_changes.py
python3 tools/test_pullfrog_command.py
```

### Upstream import (`SchallPickupTower` 2.0.1)

While `upstream=true`, keep the original mod files unchanged. The [Python job](.github/workflows/python.yml) checks Lua syntax, builds the upstream ZIP and compares its contents with the checkout. Run these checks in Bash.

```bash
git diff --exit-code f998c6e16c9fb1b1135ce62fde3284aff91a65e8 HEAD -- . ':!.*' ':!tools' ':!docs' \
  ':!AGENTS.md' ':!CONTRIBUTING.md' ':!changelog/unreleased'
git ls-files -z -- '*.lua' | xargs -0 -n1 luac5.2 -p --
python3 tools/package.py
(cd build/dist && sha256sum --check SHA256SUMS)
git ls-files -z -- '*.lua' graphics locale license.txt info.json changelog.txt thumbnail.png |
  while IFS= read -r -d '' file; do
    unzip -p build/dist/SchallPickupTower_2.0.1.zip "SchallPickupTower_2.0.1/$file" | cmp "$file" - || exit 1
  done
```

Stop here for the upstream import. Skip Luacheck, StyLua, `python3 tools/test_releases.py` and `python3 tools/validate_package.py` until the checkout contains the Continued metadata and package layout.

### Continued port (`SchallPickupTowerContinued`)

Use this section on the port PR and on `main` after it lands (`upstream=false`). CI uses Luacheck 1.2.0 and StyLua 2.5.2.

```sh
git ls-files -z -- '*.lua' | xargs -0 -n1 luac5.2 -p --
git ls-files -z -- '*.lua' | xargs -0 luacheck --
git ls-files -z -- '*.lua' | xargs -0 stylua --check --
python3 tools/test_releases.py
python3 tools/package.py
python3 tools/validate_package.py
```

For gameplay changes, run the headless scenarios in `tests/run.sh` and report the engine version and which checks ran.

## Before merging

Resolve review conversations and bring the PR branch up to date with `main`.

## Licensing

The workflows, configuration, development tools and tests are © 2026 jatmn and contributors, licensed under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). The installable ZIP excludes these files. The mod retains its [original license](license.txt).
