stds.factorio = {
  read_globals = {
    "defines", "log", "settings", "serpent",
    table = {fields = {deepcopy = {}}},
  },
}
std = "lua52+factorio"
not_globals = {"io", "os", "dofile", "loadfile", "coroutine"}
max_line_length = false
exclude_files = {"build/**", ".cache/**"}

-- Factorio's data and runtime environments expose different globals.
files["data*.lua"].globals = {"data"}
files["data*.lua"].read_globals = {"kg"}
files["settings*.lua"].globals = {"data"}
files["control.lua"].globals = {"game", "storage"}
files["control.lua"].read_globals = {"script", "prototypes", "helpers", "remote", "rendering"}
files["scripts/**"].globals = {"game", "storage"}
files["scripts/**"].read_globals = {"script", "prototypes", "helpers", "remote", "rendering"}
files["tests/**"].globals = {"game", "storage"}
files["tests/**"].read_globals = {"script", "prototypes", "helpers", "remote", "rendering"}
