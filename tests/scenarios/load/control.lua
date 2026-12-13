local name = "Schall-pickup-tower-R32"
local function setup()
  storage.towers = {}
  local planets = { "nauvis" }
  if script.active_mods["space-age"] then
    planets = { "nauvis", "vulcanus", "fulgora", "gleba", "aquilo" }
  end
  for _, planet in ipairs(planets) do
    local s = game.planets[planet].create_surface()
    s.request_to_generate_chunks({ 0, 0 }, 1)
    s.force_generate_chunk_requests()
    s.create_global_electric_network()
    local power =
      assert(s.create_entity({ name = "electric-energy-interface", position = { -5, 0 }, force = "player" }))
    power.power_production = 10000000
    local tower = assert(s.create_entity({ name = name, position = { 0, 0 }, force = "player", raise_built = true }))
    assert(s.find_entity(name .. "-upper", tower.position))
    storage.towers[planet] = tower
    for i = 1, 3000 do
      assert(s.create_entity({
        name = "item-on-ground",
        position = { -25 + i % 100 / 2, -25 + math.floor(i / 100) / 2 },
        stack = { name = "iron-plate", count = 1 },
      }))
    end
  end
end

script.on_event(defines.events.on_sector_scanned, function(e)
  if e.radar.name == name .. "-upper" then
    log("SCAN " .. e.radar.surface.name .. " " .. e.tick)
    storage.scan = storage.scan or e.tick
  end
end)

script.on_event(defines.events.on_tick, function(e)
  if e.tick == 1 then
    setup()
    if game.is_multiplayer() then
      game.speed = 40
    end
  end
  if e.tick == 1700 and game.is_multiplayer() then
    game.server_save("tower-load")
  end
  if e.tick < 1750 then
    return
  end
  local total, expected = 0, 0
  for planet, tower in pairs(storage.towers) do
    local got = tower.get_inventory(defines.inventory.chest).get_item_count("iron-plate")
    if e.tick == 2050 then
      local r = tower.surface.find_entity(name .. "-upper", tower.position)
      log(planet .. " count=" .. got .. " progress=" .. r.radar_scan_progress .. " energy=" .. r.energy)
    end
    total, expected = total + got, expected + 3000
  end
  local delta = total - (storage.last or 0)
  storage.last = total
  storage.peak = math.max(storage.peak or 0, delta)
  local setting = settings.global["Schall-PT-scan-budget"]
  if setting then
    assert(delta <= setting.value, "global budget exceeded")
  end
  if total > 0 and total < expected and not storage.saved and game.is_multiplayer() then
    storage.saved = true
    game.server_save("tower-mid")
  end
  if total == expected then
    for _, tower in pairs(storage.towers) do
      assert(tower.surface.count_entities_filtered({ type = "item-entity", area = { { -26, -26 }, { 26, -9 } } }) == 0)
    end
    log("COLLECTED " .. total .. " peak=" .. storage.peak .. " elapsed=" .. (e.tick - storage.scan) .. " ticks")
    script.on_event(defines.events.on_tick, nil)
    script.finish_test()
  end
  assert(e.tick < 2400, "pickup incomplete: " .. total)
end)
