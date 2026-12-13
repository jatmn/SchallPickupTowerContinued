-- Shared by the data and control stages. Keep the original prototype names for old saves.
local towers = {}
for tier = 1, settings.startup["Schall-PT-tier-max"].value do
  local radius = 32 * tier
  local name = "Schall-pickup-tower-R" .. radius
  towers[tier] = {
    name = name,
    radar = name .. "-upper",
    tech = "Schall-pickup-tower-" .. tier,
    radius = radius,
    seconds = 30 * tier,
    watts = 250000 * tier * tier,
  }
end
return towers
