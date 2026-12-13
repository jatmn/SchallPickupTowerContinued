local towers = require("towers")
local sounds = require("__base__.prototypes.item_sounds")
local chest = data.raw.container["steel-chest"]
local graphics = "__SchallPickupTowerContinued__/graphics/"
local colour = settings.startup["Schall-PT-range-colour"].value

local function description(t)
  local mega = t.watts >= 1000000
  local prefix = mega and "si-prefix-symbol-mega" or "si-prefix-symbol-kilo"
  return {
    "",
    { "entity-description.Schall-pickup-tower" },
    { "description.Schall-pickup-range", tostring(t.radius) },
    { "description.Schall-pickup-interval", { "time-symbol-seconds", tostring(t.seconds) } },
    {
      "description.Schall-energy-consumption",
      tostring(t.watts / (mega and 1000000 or 1000)),
      { "", { prefix }, { "si-unit-symbol-watt" } },
    },
  }
end

local function sprite(file)
  return {
    filename = graphics .. "entity/pickup-tower-" .. file .. ".png",
    scale = 0.5,
    width = 320,
    height = 320,
    shift = { 0.85, -1.1 },
  }
end

local function entities(tier, t)
  local icons = {
    { icon = graphics .. "icons/pickup-tower.png", icon_size = 128 },
    { icon = graphics .. "icons/mk" .. tier .. ".png", icon_size = 128 },
  }
  local item = {
    type = "item",
    name = t.name,
    icons = icons,
    place_result = t.name,
    subgroup = "storage",
    order = "i[pickup]-" .. tier,
    stack_size = 50,
    weight = 10 * kg * 2 ^ tier,
    inventory_move_sound = sounds.metal_large_inventory_move,
    pick_sound = sounds.metal_large_inventory_pickup,
    drop_sound = sounds.metal_large_inventory_move,
  }
  -- Retain the old hidden item so existing inventories and references survive.
  local hidden = table.deepcopy(item)
  hidden.name, hidden.hidden = t.radar, true

  local box = { { -0.7, -0.7 }, { 0.7, 0.7 } }
  local base = {
    type = "container",
    name = t.name,
    icons = icons,
    localised_description = description(t),
    flags = { "placeable-player", "player-creation", "not-upgradable" },
    minable = { mining_time = 0.5, result = t.name },
    max_health = 350,
    corpse = "medium-remnants",
    resistances = chest.resistances,
    open_sound = chest.open_sound,
    close_sound = chest.close_sound,
    collision_box = box,
    selection_box = box,
    selection_priority = 60,
    damaged_trigger_effect = chest.damaged_trigger_effect,
    impact_category = "metal",
    inventory_size = 40,
    quality_indicator_scale = 0,
    picture = { layers = { chest.picture, sprite("base") } },
    radius_visualisation_specification = {
      sprite = {
        filename = graphics .. "entity/pickup-tower-radius.png",
        width = 64,
        height = 64,
        scale = 0.5,
        tint = colour,
      },
      distance = t.radius,
    },
    circuit_connector = chest.circuit_connector,
    circuit_wire_max_distance = chest.circuit_wire_max_distance,
  }

  local sheet = sprite("sheet")
  sheet.direction_count, sheet.line_length, sheet.priority = 16, 4, "high"
  local radar = {
    type = "radar",
    name = t.radar,
    icons = icons,
    localised_description = description(t),
    flags = { "not-blueprintable", "not-deconstructable", "not-upgradable", "placeable-off-grid" },
    hidden = true,
    create_ghost_on_death = false,
    max_health = 350,
    collision_mask = { layers = {} },
    collision_box = box,
    selection_box = { { -1, -1 }, { 1, 1 } },
    selection_priority = 40,
    energy_per_sector = t.watts * t.seconds .. "J",
    energy_usage = t.watts .. "W",
    max_distance_of_sector_revealed = 0,
    max_distance_of_nearby_sector_revealed = tier,
    energy_per_nearby_scan = "250kJ",
    energy_source = { type = "electric", usage_priority = "secondary-input" },
    pictures = sheet,
    working_sound = data.raw.radar.radar.working_sound,
  }
  data:extend({ item, hidden, base, radar })
end

local function unlock(tier, t)
  local ingredients, prerequisites
  if tier == 1 then
    ingredients = { { type = "item", name = "radar", amount = 1 }, { type = "item", name = "steel-chest", amount = 1 } }
    prerequisites = { "military-science-pack", "electric-energy-distribution-1" }
  else
    ingredients = { { type = "item", name = towers[tier - 1].name, amount = 4 } }
    prerequisites = { towers[tier - 1].tech }
    if tier == 2 then
      prerequisites[2] = "electric-energy-distribution-2"
    end
  end
  local circuits = { "electronic-circuit", "advanced-circuit", "advanced-circuit", "processing-unit" }
  ingredients[#ingredients + 1] = { type = "item", name = circuits[tier], amount = 10 }
  local science = { { "automation-science-pack", 1 }, { "logistic-science-pack", 1 } }
  if tier >= 2 then
    science[#science + 1] = { "chemical-science-pack", 1 }
  end
  science[#science + 1] = { "military-science-pack", 1 }
  if tier == 4 then
    science[#science + 1] = { "utility-science-pack", 1 }
  end
  local times = { 15, 30, 30, 45 }
  data:extend({
    {
      type = "recipe",
      name = t.name,
      enabled = false,
      energy_required = 20 * tier - 10,
      ingredients = ingredients,
      results = { { type = "item", name = t.name, amount = 1 } },
    },
    {
      type = "technology",
      name = t.tech,
      order = "c-e-c",
      upgrade = true,
      icon = graphics .. "technology/pickup-tower.png",
      icon_size = 256,
      effects = { { type = "unlock-recipe", recipe = t.name } },
      prerequisites = prerequisites,
      unit = { count = 100 + 50 * tier, ingredients = science, time = times[tier] },
    },
  })
end

for tier, tower in ipairs(towers) do
  entities(tier, tower)
  unlock(tier, tower)
end
