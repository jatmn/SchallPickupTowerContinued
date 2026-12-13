# Contributing

Use a Conventional Commit subject for commits and PR titles, such as `fix: respect the tower inventory bar`. Keep gameplay changes compatible with existing saves, the base game and Space Age. Add a [player note](changelog/unreleased/README.md) for gameplay, compatibility or installation changes. Leave version bumps and tags to the [release workflow](docs/maintainers/releases.md).

## Validation before commits and PR updates

Run the applicable checks from the repository root. The workflow uses Lua 5.2, Luacheck 1.2.0, StyLua 2.5.2, Python 3.12, Ruff 0.17.3 and actionlint 1.7.12.

```sh
git diff --check
git ls-files -z -- '*.lua' | xargs -0 -n1 luac5.2 -p --
git ls-files -z -- '*.lua' | xargs -0 luacheck --
git ls-files -z -- '*.lua' | xargs -0 stylua --check --
ruff check tools
actionlint
python3 tools/test_ci_changes.py
python3 tools/test_pullfrog_command.py
python3 tools/test_releases.py
python3 tools/package.py
python3 tools/validate_package.py
```

Before the Continued port lands, CI checks the unchanged 2.0.1 import, Lua syntax and its archive instead of applying Continued formatting and release validation. Once the port lands, run the headless scenarios in `tests/run.sh` for gameplay changes. Report the engine version and which checks ran. CI selects jobs from the full diff and reports a single required **CI result**. Resolve review conversations before merging. Main requires a PR and an up-to-date branch.

## Licensing

The workflows, configuration, development tools and tests are © 2026 jatmn and contributors, licensed under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). The installable ZIP excludes these files. The mod retains its [original license](license.txt).
