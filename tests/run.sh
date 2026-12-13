#!/usr/bin/env bash
# Run against a clean mod directory with Factorio headless 2.1.24+.
set -euo pipefail
factorio=${FACTORIO:-factorio}
root=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
if [[ $# == 0 ]]; then
  ln -s "$root" "$work/SchallPickupTowerContinued"
else
  cp "$1" "$work/"
fi
cp -R "$root/tests" "$work/TowerTests"

scenario() {
  echo "Running $1"
  "$factorio" --mod-directory "$work" --test-scenario "TowerTests/$1" --map-gen-seed 12345 --test-arg "${2:-default}"
}

scenario behavior
scenario budget
scenario load
for tier in 1 2 3 4; do
  rm -f "$work/mod-settings.dat"
  echo "data.raw['int-setting']['Schall-PT-tier-max'].default_value = $tier" > "$work/TowerTests/settings-updates.lua"
  scenario tiers "$tier"
done
rm "$work/TowerTests/settings-updates.lua" "$work/mod-settings.dat"
cat > "$work/mod-list.json" <<'JSON'
{"mods":[{"name":"base","enabled":true},{"name":"space-age","enabled":false},
{"name":"quality","enabled":false},{"name":"elevated-rails","enabled":false},
{"name":"recycler","enabled":false},{"name":"SchallPickupTowerContinued","enabled":true},
{"name":"TowerTests","enabled":true}]}
JSON
scenario behavior
scenario budget
scenario load
