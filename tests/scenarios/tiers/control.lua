local max = settings.startup["Schall-PT-tier-max"].value
script.on_event(defines.events.on_tick, function(e)
  if e.tick == 0 then
    return
  end
  if e.tick == 1 then
    assert(max == tonumber(script.test_arg), "Unexpected startup tier " .. max)
    storage.tests = {}
    local s = game.surfaces[1]
    s.create_global_electric_network()
    local power = s.create_entity({ name = "electric-energy-interface", position = { -5, 0 }, force = "player" })
    power.power_production = 10000000
    for tier = 1, 4 do
      local radius, x = 32 * tier, (tier - 1) * 280
      local name = "Schall-pickup-tower-R" .. radius
      assert((prototypes.entity[name] ~= nil) == (tier <= max))
      if tier <= max then
        local preview = assert(prototypes.entity[name].radius_visualisation_specification)
        assert(preview.draw_in_cursor and preview.distance == radius)
        assert(prototypes.recipe[name] and prototypes.technology["Schall-pickup-tower-" .. tier])
        s.request_to_generate_chunks({ x, 0 }, 5)
        s.force_generate_chunk_requests()
        local tower = s.create_entity({ name = name, force = "player", position = { x, 0 }, raise_built = true })
        local inside = assert(s.create_entity({
          name = "item-on-ground",
          position = { x + radius - 1, radius - 1 },
          stack = { name = "iron-plate", count = tier },
        }))
        local outside = assert(s.create_entity({
          name = "item-on-ground",
          position = { x + radius + 2, 0 },
          stack = { name = "copper-plate", count = 1 },
        }))
        storage.tests[tier] = { tower = tower, inside = inside, outside = outside }
      end
    end
  end
  for tier, test in ipairs(storage.tests) do
    if e.tick == tier * 1800 then
      assert(test.inside.valid)
    end
    if e.tick == tier * 1800 + 10 then
      assert(not test.inside.valid and test.outside.valid and test.tower.get_item_count() == tier)
      if tier == max then
        script.finish_test()
      end
    end
  end
end)
