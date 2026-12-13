local name = "Schall-pickup-tower-R32"
local upper = name .. "-upper"
local space = script.active_mods["space-age"]
local quality = space and "rare" or "normal"
local function count_views()
  return #rendering.get_all_objects("SchallPickupTowerContinued")
end

local function setup()
  local s = game.surfaces[1]
  s.request_to_generate_chunks({ 200, 0 }, 8)
  s.force_generate_chunk_requests()
  local tiles = {}
  for x = -10, 425 do
    for y = -4, 25 do
      tiles[#tiles + 1] = { name = "stone-path", position = { x, y } }
    end
  end
  s.set_tiles(tiles)
  s.create_global_electric_network()
  local power = s.create_entity({ name = "electric-energy-interface", force = "player", position = { -6, 0 } })
  power.power_production = 10000000
  local function tower(x)
    local c = assert(s.create_entity({ name = name, position = { x, 0 }, force = "player", raise_built = true }))
    local r = assert(s.find_entity(upper, c.position))
    assert(not r.destructible)
    return c, c.get_inventory(defines.inventory.chest)
  end
  local function drop(x, item, n, q, y)
    return assert(s.create_entity({
      name = "item-on-ground",
      position = { x, y or 5 },
      stack = { name = item, count = n, quality = q or "normal" },
    }))
  end

  local player = game.get_player(1)
  assert(player.cursor_stack.set_stack({ name = name, count = 1 }))
  local pos = { x = 4, y = -2 }
  assert(player.can_build_from_cursor({ position = pos }))
  player.build_from_cursor({ position = pos })
  local placed = assert(s.find_entity(name, pos))
  assert(placed.position.x == pos.x and placed.position.y == pos.y and s.find_entity(upper, pos))
  placed.destroy({ raise_destroy = true })

  local _, bar = tower(0)
  bar.set_bar(2)
  bar.insert({ name = "iron-plate", count = 93 })
  storage.bar, storage.left = bar, drop(2, "iron-plate", 32)
  storage.outside = drop(34, "copper-plate", 5)

  local c, filtered = tower(80)
  storage.filtered = filtered
  local wire = defines.wire_connector_id.circuit_red
  local comb = s.create_entity({ name = "constant-combinator", force = "player", position = { 83, 0 } })
  local section = comb.get_or_create_control_behavior().get_section(1)
  section.set_slot(1, { value = { type = "item", name = "iron-plate", quality = quality }, min = -107 })
  assert(c.get_wire_connector(wire, true).connect_to(comb.get_wire_connector(wire, true)))
  filtered.insert({ name = "iron-plate", quality = quality, count = 98 })
  for i = 1, 600 do
    drop(51 + i % 30 * 0.5, "copper-plate", 1, nil, 8 + math.floor(i / 30) * 0.5)
  end
  if space then
    storage.normal = drop(65, "iron-plate", 20)
  end
  storage.request = drop(103, "iron-plate", 29, quality)

  local _, special = tower(160)
  storage.special = special
  local plan = drop(161, "blueprint", 1)
  plan.stack.label = "keep me"
  local armor = drop(162, "power-armor", 1)
  assert(armor.stack.grid.put({ name = "solar-panel-equipment" }))
  if space then
    local fruit = drop(163, "yumako", 10)
    fruit.stack.spoil_percent = 0.3
    storage.spoil_tick = fruit.stack.spoil_tick
  end

  local _, only = tower(240)
  only.set_bar(2)
  storage.only = only
  drop(241, "blueprint-book", 1).stack.label = "slot one"
  local _, a = tower(320)
  local _, b = tower(330)
  storage.a, storage.b = a, b
  drop(325, "steel-plate", 17)

  local clone = assert(c.clone({ position = { 400, 0 } }))
  assert(s.count_entities_filtered({ position = clone.position, name = upper }) == 1)
  local other = s.create_entity({ name = "radar", position = clone.position, force = "player" })
  clone.destroy({ raise_destroy = true })
  assert(other.valid and not s.find_entity(upper, { 400, 0 }))
  other.destroy()
  local silent = tower(408)
  storage.registration = script.register_on_object_destroyed(silent)
  storage.destroyed = 0
  for _, x in ipairs({ 412, 408, 412, 408 }) do
    assert(silent.teleport({ x, 0 }, nil, true))
    assert(script.register_on_object_destroyed(silent) == storage.registration)
  end
  silent.destroy()
  local repair = tower(416)
  assert(repair.teleport({ 420, 0 }, nil, true))
  assert(not s.find_entity(upper, { 416, 0 }))
  s.find_entity(upper, repair.position).destroy()
  assert(game.get_player(1).cursor_stack.set_stack({ name = name, count = 1 }))
end

script.on_event(defines.events.on_object_destroyed, function(e)
  if e.registration_number == storage.registration then
    storage.destroyed = storage.destroyed + 1
  end
end)

script.on_event(defines.events.on_tick, function(e)
  local s = game.surfaces[1]
  local player = game.get_player(1)
  if e.tick == 1 then
    setup()
  end
  if e.tick == 5 then
    assert(storage.destroyed == 1 and not s.find_entity(upper, { 412, 0 }))
    assert(not s.find_entity(upper, { 408, 0 }) and s.find_entity(upper, { 420, 0 }))
    assert(count_views() == 7, "expected 7 views, got " .. count_views())
    player.cursor_stack.clear()
  end
  if e.tick == 8 then
    assert(count_views() == 0)
    player.cursor_ghost = name
  end
  if e.tick == 11 then
    assert(count_views() == 7)
    player.cursor_ghost = nil
  end
  if e.tick == 2000 then
    assert(storage.left.stack.count == 25 and storage.bar[1].count == 100)
    assert(storage.outside.valid)
    assert(storage.only[1].label == "slot one")
    assert(storage.special.find_item_stack("blueprint").label == "keep me")
    assert(#storage.special.find_item_stack("power-armor").grid.equipment == 1)
    if space then
      assert(storage.special.find_item_stack("yumako").spoil_tick == storage.spoil_tick)
      assert(storage.normal.stack.count == 20)
    end
    assert(storage.a.get_item_count() + storage.b.get_item_count() == 17)
    assert(storage.filtered.get_item_count() == 107, serpent.line(storage.filtered.get_contents()))
    assert(storage.request.stack.count == 20)
  end
  if e.tick == 3800 then
    assert(storage.request.stack.count == 20 and storage.filtered.get_item_count() == 107)
    script.finish_test()
  end
end)
