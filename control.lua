local pickup = require("scripts.pickup")
local ranges = require("scripts.ranges")
local events = defines.events
local bases, uppers, names = {}, {}, {}
local base_filters, radar_filters, all_filters = {}, {}, {}
for _, t in ipairs(require("towers")) do
  bases[t.name], uppers[t.radar] = t, t
  names[#names + 1] = t.name
  names[#names + 1] = t.radar
  base_filters[#base_filters + 1] = { filter = "name", name = t.name }
  radar_filters[#radar_filters + 1] = { filter = "name", name = t.radar }
  all_filters[#all_filters + 1] = base_filters[#base_filters]
  all_filters[#all_filters + 1] = radar_filters[#radar_filters]
end

local function forget(tower)
  storage.towers[tower.id] = nil
  storage.by_radar[tower.radar_id] = nil
  -- Factorio keeps one registration per object until destruction. Reattaching
  -- a live chest after teleport or rebuild returns the same registration ID.
  storage.destroyed[tower.base_registration] = nil
  storage.destroyed[tower.radar_registration] = nil
  ranges.remove(tower)
  if tower.radar.valid then
    tower.radar.destroy()
  end
end

local function attach(chest)
  if not chest.valid or storage.towers[chest.unit_number] then
    return
  end
  local spec = bases[chest.name]
  local surface, pos = chest.surface, chest.position
  -- Adopt a matching legacy radar (old saves offset it by 0.01 tiles).
  local radar
  for _, candidate in pairs(surface.find_entities_filtered({ name = spec.radar, position = pos })) do
    if not storage.by_radar[candidate.unit_number] then
      if not radar and candidate.quality == chest.quality then
        radar = candidate
      else
        candidate.destroy()
      end
    end
  end
  if radar then
    if radar.force_index ~= chest.force_index then
      radar.force = chest.force
    end
  else
    radar = surface.create_entity({ name = spec.radar, position = pos, force = chest.force, quality = chest.quality })
  end
  if not radar then
    log("Could not create " .. spec.radar .. " on " .. surface.name .. " at " .. serpent.line(pos))
    return
  end
  radar.destructible = false
  local tower = {
    chest = chest,
    radar = radar,
    radius = spec.radius,
    id = chest.unit_number,
    radar_id = radar.unit_number,
    base_registration = script.register_on_object_destroyed(chest),
    radar_registration = script.register_on_object_destroyed(radar),
  }
  storage.towers[tower.id] = tower
  storage.by_radar[tower.radar_id] = tower
  storage.destroyed[tower.base_registration] = tower
  storage.destroyed[tower.radar_registration] = tower
  ranges.add(tower)
end

local function rebuild_surface(surface)
  local entities = surface.find_entities_filtered({ name = names })
  for _, entity in pairs(entities) do
    if entity.valid and bases[entity.name] then
      attach(entity)
    end
  end
  for _, entity in pairs(entities) do
    if entity.valid and uppers[entity.name] and not storage.by_radar[entity.unit_number] then
      entity.destroy()
    end
  end
end

local function rebuild()
  storage.towers, storage.by_radar, storage.destroyed, storage.views = {}, {}, {}, {}
  storage.queue = nil
  script.on_event(events.on_tick, nil)
  for _, surface in pairs(game.surfaces) do
    rebuild_surface(surface)
  end
  ranges.reset()
end

script.on_init(rebuild)
script.on_configuration_changed(rebuild)
script.on_load(pickup.resume)
script.on_event(events.on_surface_imported, function(e)
  rebuild_surface(game.get_surface(e.surface_index))
end)

local function built(e)
  attach(e.entity)
end

local function removed(e)
  if not e.entity.valid then
    return
  end
  local tower = storage.towers[e.entity.unit_number]
  if tower then
    forget(tower)
  end
end

for _, event in ipairs({
  events.on_built_entity,
  events.on_robot_built_entity,
  events.on_space_platform_built_entity,
  events.script_raised_built,
  events.script_raised_revive,
}) do
  script.on_event(event, built, base_filters)
end
for _, event in ipairs({
  events.on_player_mined_entity,
  events.on_robot_mined_entity,
  events.on_space_platform_mined_entity,
  events.on_entity_died,
  events.script_raised_destroy,
}) do
  script.on_event(event, removed, base_filters)
end

script.on_event(events.on_entity_cloned, function(e)
  local entity = e.destination
  if not entity.valid then
    return
  end
  -- Area cloning may copy both halves, in either order. The new chest owns its own radar.
  if bases[entity.name] then
    attach(entity)
  else
    entity.destroy()
  end
end, all_filters)

script.on_event(events.script_raised_teleported, function(e)
  removed(e)
  attach(e.entity)
end, base_filters)

-- Also covers silent script destruction, chunk deletion and surface clearing.
script.on_event(events.on_object_destroyed, function(e)
  local tower = storage.destroyed[e.registration_number]
  if not tower then
    return
  end
  forget(tower)
  if tower.chest.valid then
    attach(tower.chest)
  end
end)

script.on_event(events.on_sector_scanned, function(e)
  local radar = e.radar
  if not radar.valid then
    return
  end
  local tower = storage.by_radar[radar.unit_number]
  if tower and tower.chest.valid then
    pickup.enqueue(tower)
  end
end, radar_filters)

script.on_event({
  events.on_player_cursor_stack_changed,
  events.on_player_changed_surface,
  events.on_player_changed_force,
  events.on_player_joined_game,
}, function(e)
  ranges.refresh(game.get_player(e.player_index))
end)
script.on_event({ events.on_player_left_game, events.on_player_removed }, function(e)
  ranges.clear(e.player_index)
end)
script.on_event(events.on_forces_merged, ranges.reset)
script.on_event(events.on_runtime_mod_setting_changed, function(e)
  if e.setting == "Schall-PT-range-force-disable" then
    ranges.reset()
  elseif e.setting == "Schall-PT-range-show" then
    ranges.refresh(game.get_player(e.player_index))
  end
end)
