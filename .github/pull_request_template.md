## Summary

Describe the player or maintainer impact and link any related issues.

## Validation

List the checks run, their results and any limitations. For gameplay changes include the engine version and relevant save or performance scenarios.

- [ ] The PR title follows Conventional Commits.
- [ ] Player-facing changes include a file under `changelog/unreleased/`.
- [ ] The latest commit passes the applicable common and mod-specific checks in `CONTRIBUTING.md`. Choose by the name in `info.json`.
  - `SchallPickupTower` 2.0.1 — verify the unchanged import, Lua syntax and ZIP contents.
  - `SchallPickupTowerContinued` only — run Luacheck, StyLua, `python3 tools/test_releases.py`, `python3 tools/package.py` and `python3 tools/validate_package.py` as applicable.
- [ ] Any added material has appropriate permission and credit.
