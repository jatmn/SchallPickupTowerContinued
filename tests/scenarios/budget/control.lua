-- Both sweeps fit in one search each, but together exceed one tick's budget.
local name = "Schall-pickup-tower-R32"
local budget = settings.global["Schall-PT-scan-budget"].value
local size = math.floor(budget * 3 / 4)

local function setup(s)
  s.request_to_generate_chunks({ 40, 0 }, 3)
  s.force_generate_chunk_requests()
  s.create_global_electric_network()
  local power = s.create_entity({ name = "electric-energy-interface", position = { -5, 0 }, force = "player" })
  power.power_production = 10000000
  storage.towers = {}
  for _, x in ipairs({ 0, 80 }) do
    local chest = s.create_entity({ name = name, position = { x, 0 }, force = "player", raise_built = true })
    table.insert(storage.towers, chest)
    for i = 1, size do
      assert(s.create_entity({
        name = "item-on-ground",
        position = { x + i % 16 / 2, 5 + math.floor(i / 16) / 2 },
        stack = { name = "iron-plate", count = 1 },
      }))
    end
  end
end

script.on_event(defines.events.on_tick, function(e)
  local s = game.surfaces[1]
  if e.tick == 1 then
    setup(s)
  end
  if e.tick < 1800 then
    return
  end
  assert(e.tick < 1820, "synchronized sweeps did not finish")
  local a, b = storage.towers[1], storage.towers[2]
  if storage.late then
    assert(a.get_item_count("iron-plate") == size and b.get_item_count("iron-plate") == size)
    assert(storage.late.valid, "a partially consumed page was searched again")
    script.finish_test()
  elseif a.get_item_count() + b.get_item_count() > 0 then
    assert(a.get_item_count() + b.get_item_count() == budget)
    local partial = a.get_item_count() < size and a or b
    -- A drop after the search should wait for the next sweep.
    storage.late = assert(s.create_entity({
      name = "item-on-ground",
      position = { partial.position.x + 4, -5 },
      stack = { name = "copper-plate", count = 1 },
    }))
  end
end)
