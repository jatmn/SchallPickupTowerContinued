local pickup = {}
local red = defines.wire_connector_id.circuit_red
local green = defines.wire_connector_id.circuit_green

-- Snapshot requests once per sweep. The chest's own output changes as it fills.
-- A connected network can have no signals when the last request reaches zero.
local function requests(chest)
  local signals = chest.get_signals(red, green)
  if not signals and not chest.get_circuit_network(red) and not chest.get_circuit_network(green) then
    return nil
  end
  local wanted, count = {}, 0
  for _, entry in ipairs(signals or {}) do
    local id = entry.signal
    if not id.type and entry.count < 0 then
      local qualities = wanted[id.name] or {}
      wanted[id.name] = qualities
      qualities[id.quality or "normal"] = -entry.count
      count = count + 1
    end
  end
  return wanted, count
end

-- Only a request ending inside a stack needs the amount-taking slot API.
-- The source always has a remainder here. Respect the chest bar even for slot 1.
local function transfer_part(inv, stack, amount)
  local before, name = stack.count, stack.name
  local keep = before - amount
  local empty
  for i = 1, inv.get_bar() - 1 do
    local slot = inv[i]
    if slot.valid_for_read then
      if slot.name == name and slot.transfer_stack(stack, stack.count - keep) then
        return amount
      end
    elseif not empty then
      empty = slot
    end
  end
  if empty then
    empty.transfer_stack(stack, stack.count - keep)
  end
  return before - stack.count
end

local function collect(job, inv, stack)
  -- Full transfer invalidates the ground entity and stack. Read identity first,
  -- and skip even those reads for unwired towers with no viewers.
  local totals, wanted = job.totals, job.wanted
  if not totals and not wanted then
    return inv.transfer_from_stack(stack)
  end
  local name = stack.name
  if wanted and not wanted[name] then
    return
  end
  local quality = stack.quality.name
  local remaining = wanted and wanted[name][quality]
  if wanted and not remaining then
    return
  end

  local moved
  if remaining and remaining < stack.count then
    moved = transfer_part(inv, stack, remaining)
  else
    moved = inv.transfer_from_stack(stack)
  end
  if moved > 0 then
    if wanted then
      if moved == remaining then
        wanted[name][quality] = nil
        job.outstanding = job.outstanding - 1
      else
        wanted[name][quality] = remaining - moved
      end
    end
    if totals then
      local counts = totals[name] or {}
      totals[name] = counts
      counts[quality] = (counts[quality] or 0) + moved
    end
  end
  return moved
end

local function show_totals(chest, inv, totals)
  local pos = chest.position
  for name, qualities in pairs(totals) do
    for quality, count in pairs(qualities) do
      pos.y = pos.y + 0.5
      local normal = quality == "normal"
      local icon = "[item=" .. name .. (normal and "" or ",quality=" .. quality) .. "]"
      local text = {
        normal and "show-diff-normal" or "show-diff-quality",
        "+" .. count,
        icon,
        inv.get_item_count({ name = name, quality = quality }),
        prototypes.item[name].localised_name,
        prototypes.quality[quality].localised_name,
      }
      for _, player in pairs(chest.force.connected_players) do
        if player.surface_index == chest.surface_index then
          player.create_local_flying_text({ surface = chest.surface, position = pos, text = text, speed = 10 })
        end
      end
    end
  end
end

local function begin(job, chest)
  job.wanted, job.outstanding = requests(chest)
  if job.outstanding == 0 then
    return false
  end
  for _, player in pairs(chest.force.connected_players) do
    if player.surface_index == chest.surface_index then
      job.totals = {}
      break
    end
  end
  local p, r = chest.position, job.tower.radius
  job.areas = { { { p.x - r, p.y - r }, { p.x + r, p.y + r } } }
  return true
end

-- A fixed result limit alone can permanently hide matching items behind rejected
-- ones. Subdivide only on overflow, retaining bounds instead of a planet's items.
local function split(areas, box)
  local x, y = box[1][1], box[1][2]
  local right, bottom = box[2][1], box[2][2]
  local mx, my = (x + right) / 2, (y + bottom) / 2
  areas[#areas + 1] = { { x, y }, { mx, my } }
  areas[#areas + 1] = { { mx, y }, { right, my } }
  areas[#areas + 1] = { { x, my }, { mx, bottom } }
  areas[#areas + 1] = { { mx, my }, { right, bottom } }
end

local function page(job, chest, inv, budget, page_size)
  local items, first = job.items, job.first or 1
  if not items then
    local box = table.remove(job.areas)
    local query = { type = "item-entity", area = box }
    -- Scripted drops may coincide exactly. At tile scale take one snapshot
    -- and consume it over multiple ticks, so even identical positions terminate.
    if box[2][1] - box[1][1] > 1 then
      -- Size the search independently of earlier towers. A partial tick can
      -- resume the same page without subdividing an uncrowded area.
      query.limit = page_size + 1
    end
    items = chest.surface.find_entities_filtered(query)
    if query.limit and #items == query.limit then
      split(job.areas, box)
      items[query.limit] = nil
    end
  end

  local last = math.min(#items, first + budget - 1)
  for i = first, last do
    local item = items[i]
    if item.valid then
      local moved = collect(job, inv, item.stack)
      if job.outstanding == 0 or (moved == 0 and inv.is_full()) then
        return i - first + 1, false
      end
    end
  end
  if last < #items then
    job.items, job.first = items, last + 1
  else
    job.items, job.first = nil, nil
  end
  return last - first + 1, job.items ~= nil or #job.areas > 0
end

local function step(job, budget, page_size)
  local tower = job.tower
  local chest = tower.chest
  if not chest.valid or not tower.radar.valid or storage.towers[tower.id] ~= tower then
    return 0
  end
  local inv = chest.get_inventory(defines.inventory.chest)
  local used, more = 0, false
  if not inv.is_full() and (job.areas or begin(job, chest)) then
    used, more = page(job, chest, inv, budget, page_size)
  end
  if not more and job.totals then
    show_totals(chest, inv, job.totals)
  end
  return used, more
end

-- One round-robin queue across all surfaces. Bound empty searches separately.
local function push(q, job)
  q.tail = q.tail + 1
  q[q.tail] = job
end

local function work()
  local q = storage.queue
  local page_size = settings.global["Schall-PT-scan-budget"].value
  local budget = page_size
  for _ = 1, 8 do
    local job = q[q.head]
    q[q.head] = nil
    q.head = q.head + 1
    local used, more = step(job, budget, page_size)
    if more then
      push(q, job)
    else
      job.tower.pending = nil
    end
    if q.head > q.tail then
      storage.queue = nil
      script.on_event(defines.events.on_tick, nil)
      break
    end
    budget = budget - used
    if budget == 0 then
      break
    end
  end
end

function pickup.resume()
  if storage.queue then
    script.on_event(defines.events.on_tick, work)
  end
end

function pickup.enqueue(tower)
  if tower.pending then
    return
  end
  if not storage.queue then
    storage.queue = { head = 1, tail = 0 }
    pickup.resume()
  end
  tower.pending = true
  push(storage.queue, { tower = tower })
end

return pickup
