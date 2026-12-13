local ranges = {}
local colour = settings.startup["Schall-PT-range-colour"].value
local tint = { r = colour.r / 4, g = colour.g / 4, b = colour.b / 4, a = 0.05 }
local names = {}
for _, t in ipairs(require("towers")) do
  names[t.name] = true
end

local function holding(player)
  if
    settings.global["Schall-PT-range-force-disable"].value or not player.mod_settings["Schall-PT-range-show"].value
  then
    return false
  end
  local stack = player.cursor_stack
  if stack and stack.valid_for_read then
    return names[stack.name]
  end
  local ghost = player.cursor_ghost
  return ghost and names[ghost.name.name]
end

local function draw(view, index, tower)
  local chest, r = tower.chest, tower.radius
  if chest.valid and chest.surface_index == view.surface and chest.force_index == view.force then
    view.objects[tower.id] = rendering.draw_rectangle({
      players = { index },
      surface = chest.surface,
      color = tint,
      filled = true,
      draw_on_ground = true,
      left_top = { entity = chest, offset = { -r, -r } },
      right_bottom = { entity = chest, offset = { r, r } },
    })
  end
end

function ranges.add(tower)
  for index, view in pairs(storage.views) do
    draw(view, index, tower)
  end
end

function ranges.remove(tower)
  for _, view in pairs(storage.views) do
    local object = view.objects[tower.id]
    if object and object.valid then
      object.destroy()
    end
    view.objects[tower.id] = nil
  end
end

function ranges.clear(index)
  local view = storage.views[index]
  if not view then
    return
  end
  for _, object in pairs(view.objects) do
    if object.valid then
      object.destroy()
    end
  end
  storage.views[index] = nil
end

function ranges.refresh(player)
  local index = player.index
  local view = storage.views[index]
  if not holding(player) then
    return ranges.clear(index)
  end
  if view and view.surface == player.surface_index and view.force == player.force_index then
    return
  end
  ranges.clear(index)
  view = { surface = player.surface_index, force = player.force_index, objects = {} }
  storage.views[index] = view
  for _, tower in pairs(storage.towers) do
    draw(view, index, tower)
  end
end

function ranges.reset()
  rendering.clear(script.mod_name)
  storage.views = {}
  for _, player in pairs(game.connected_players) do
    ranges.refresh(player)
  end
end

return ranges
