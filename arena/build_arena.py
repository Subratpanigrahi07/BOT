import json
import os
import re
import shutil
import subprocess
import sys

ROOT = r"c:\Users\subra\OneDrive\CODE CONQUEST"
V2_ENGINE = os.path.join(ROOT, "v2_baseline", "code-conquest-starter-kit", "Engine")
ARENA_DIR = os.path.join(ROOT, "arena")
ARENA_ENG = os.path.join(ARENA_DIR, "engine")
STARTER_CPP_DIR = os.path.join(ARENA_DIR, "bots", "starter_cpp")
STARTER_PY_DIR = os.path.join(ARENA_DIR, "bots", "starter_python")
V2_BOT_DIR = os.path.join(ARENA_DIR, "bots", "v2_bot")

os.makedirs(ARENA_ENG, exist_ok=True)
os.makedirs(STARTER_CPP_DIR, exist_ok=True)
os.makedirs(STARTER_PY_DIR, exist_ok=True)
os.makedirs(V2_BOT_DIR, exist_ok=True)

# 1. Convert config.hpp to C++14 (no structured bindings)
with open(os.path.join(V2_ENGINE, "engine", "config.hpp"), "r", encoding="utf-8") as f:
    cfg_hpp = f.read()

cfg_hpp = cfg_hpp.replace(
    "for(auto& [name, ptr] : fields()) if(k == name){ *ptr = std::stoi(v); return; }",
    "for(auto& np : fields()) { const char* name = np.first; int* ptr = np.second; if(k == name){ *ptr = std::stoi(v); return; } }",
)
with open(os.path.join(ARENA_ENG, "config.hpp"), "w", encoding="utf-8") as f:
    f.write(cfg_hpp)

# 2. Convert game.hpp to C++14 (mechanical replacement of structured bindings only)
with open(os.path.join(V2_ENGINE, "engine", "game.hpp"), "r", encoding="utf-8") as f:
    game_hpp = f.read()

replacements = [
    (
        "auto [x, y] = orbit(sites[0].first + OFF[k][0], sites[0].second + OFF[k][1])[p];",
        "auto _xy = orbit(sites[0].first + OFF[k][0], sites[0].second + OFF[k][1])[p]; int x = _xy.first, y = _xy.second;",
    ),
    (
        "int partner(int cell) const { auto [a, b] = portals[portal_at[cell]]; return cell == a ? b : a; }",
        "int partner(int cell) const { int a = portals[portal_at[cell]].first, b = portals[portal_at[cell]].second; return cell == a ? b : a; }",
    ),
    (
        "for(auto [a, b] : orbit(x, y)) if(idx(a, b) < me) return false;",
        "for(auto _ab : orbit(x, y)) { int a = _ab.first, b = _ab.second; if(idx(a, b) < me) return false; }",
    ),
    (
        "for(auto [a, b] : orbit(x, y)) if(inb(a, b)) g[idx(a, b)] = v;",
        "for(auto _ab : orbit(x, y)) { int a = _ab.first, b = _ab.second; if(inb(a, b)) g[idx(a, b)] = v; }",
    ),
    (
        "for(auto [sx, sy] : sites) if(!seen[idx(sx, sy)]) return false;",
        "for(auto _s : sites) { int sx = _s.first, sy = _s.second; if(!seen[idx(sx, sy)]) return false; }",
    ),
    (
        "for(auto [sx, sy] : sites) if((x - sx) * (x - sx) + (y - sy) * (y - sy) <= r2) return true;",
        "for(auto _s : sites) { int sx = _s.first, sy = _s.second; if((x - sx) * (x - sx) + (y - sy) * (y - sy) <= r2) return true; }",
    ),
    (
        "for(auto [ox, oy] : orbit(x0, y0))\n                for(int dy = -r; dy <= r; ++dy)",
        "for(auto _o : orbit(x0, y0)) { int ox = _o.first, oy = _o.second;\n                for(int dy = -r; dy <= r; ++dy)",
    ),
    (
        "if(d2 <= r * r + r && inb(x, y)) acc[idx(x, y)] += (long long)peak * (R2 - d2) / R2;\n                }",
        "if(d2 <= r * r + r && inb(x, y)) acc[idx(x, y)] += (long long)peak * (R2 - d2) / R2;\n                } }",
    ),
    (
        "for(auto [a, b] : orbit(x, y)) {",
        "for(auto _ab : orbit(x, y)) { int a = _ab.first, b = _ab.second;",
    ),
    (
        "for(auto [sx, sy] : sites) ore[idx(sx, sy)] = 0;",
        "for(auto _s : sites) { int sx = _s.first, sy = _s.second; ore[idx(sx, sy)] = 0; }",
    ),
    (
        "for(auto& [pa, pb] : portals) for(int o : {pa, pb}) if(manhattan(x, y, o % W, o / W) < 4) ok = false;",
        "for(auto& _pp : portals) { int pa = _pp.first, pb = _pp.second; for(int o : {pa, pb}) if(manhattan(x, y, o % W, o / W) < 4) ok = false; }",
    ),
    (
        "for(auto [a, b] : orbit(x, y)) if(oil[idx(a, b)] || portal_at[idx(a, b)] >= 0) clear = false;",
        "for(auto _ab : orbit(x, y)) { int a = _ab.first, b = _ab.second; if(oil[idx(a, b)] || portal_at[idx(a, b)] >= 0) clear = false; }",
    ),
    (
        "for(auto& [k, v] : f) o << k << ' ' << *v << '\\n';",
        "for(auto& _kv : f) o << _kv.first << ' ' << *_kv.second << '\\n';",
    ),
    (
        "auto [a, b] = portals[k];",
        "int a = portals[k].first, b = portals[k].second;",
    ),
    (
        "auto [vx, vy] = sites[r.owner];",
        "int vx = sites[r.owner].first, vy = sites[r.owner].second;",
    ),
    (
        "auto [vx, vy] = sites[p];",
        "int vx = sites[p].first, vy = sites[p].second;",
    ),
    (
        'for(auto& [k, v] : cfg.fields()) { s += std::string(first ? "" : ",") + "\\"" + k + "\\":" + std::to_string(*v); first = false; }',
        'for(auto& _kv : cfg.fields()) { const char* k = _kv.first; int* v = _kv.second; s += std::string(first ? "" : ",") + "\\"" + k + "\\":" + std::to_string(*v); first = false; }',
    ),
]
for old, new in replacements:
    assert old in game_hpp, f"Missing snippet: {old}"
    game_hpp = game_hpp.replace(old, new, 1)

with open(os.path.join(ARENA_ENG, "game.hpp"), "w", encoding="utf-8") as f:
    f.write(game_hpp)

# 3. Write engine_driver.cpp
driver_cpp = r'''// Windows/cross-platform headless match driver wrapping exact Game & Config.
#include "game.hpp"
#include <fstream>
#include <iostream>
#include <memory>
#include <sstream>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

using std::string;
using std::vector;

int main(int argc, char** argv) {
#ifdef _WIN32
    _setmode(0, _O_BINARY);
    _setmode(1, _O_BINARY);
#endif
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    uint64_t seed = 1;
    int P = 2;
    Config cfg;
    string replay_file, results_file;
    bool map_only = false;
    vector<string> bot_names;

    for(int i = 1; i < argc; ++i) {
        string a = argv[i];
        auto val = [&]() -> string {
            if(i + 1 >= argc) throw std::runtime_error(a + " needs value");
            return argv[++i];
        };
        if(a == "-s" || a == "--seed") seed = std::stoull(val());
        else if(a == "--players") P = std::stoi(val());
        else if(a == "--width") cfg.width = std::stoi(val());
        else if(a == "--height") cfg.height = std::stoi(val());
        else if(a == "--turns") cfg.max_turns = std::stoi(val());
        else if(a == "--set") cfg.set(val());
        else if(a == "--replay") replay_file = val();
        else if(a == "--results") results_file = val();
        else if(a == "--names") {
            std::stringstream ss(val()); string t;
            while(std::getline(ss, t, ',')) bot_names.push_back(t);
        }
        else if(a == "--map-only") map_only = true;
    }
    cfg.validate();
    Game g(cfg, P, seed);
    for(int p = 0; p < P; ++p) {
        g.pl[p].name = (p < (int)bot_names.size()) ? bot_names[p] : ("p" + std::to_string(p));
    }

    if(map_only) {
        long long total_ore = 0;
        int rocks = 0, mines = 0, oils = 0;
        for(int i = 0; i < g.W * g.H; ++i) {
            total_ore += g.ore[i];
            rocks += (g.rock[i] != 0);
            mines += (g.hazard[i] != 0);
            oils += (g.oil[i] != 0);
        }
        double rock_pct = 100.0 * rocks / (g.W * g.H);
        printf("{\"ore\":%lld,\"rock_pct\":%.1f,\"mines\":%d,\"oil\":%d,\"portals\":%d}\n",
               total_ore, rock_pct, mines, oils, (int)g.portals.size());
        return 0;
    }

    // Send INIT blocks for all players
    for(int p = 0; p < P; ++p) {
        string txt = g.init_text(p);
        std::cout << "INIT_PLAYER " << p << " " << txt.size() << "\n" << txt;
    }
    std::cout << "INIT_DONE\n" << std::flush;

    // Read init results: "START <ok_0> <ok_1> ... | <reason_0> | ..." or line per player
    string line;
    for(int p = 0; p < P; ++p) {
        if(!std::getline(std::cin, line)) return 1;
        if(!line.empty() && line.back() == '\r') line.pop_back();
        if(line.rfind("FAIL ", 0) == 0) {
            g.eliminate(p, line.substr(5));
        } else if(line.rfind("MS ", 0) == 0) {
            // ignored for init
        }
    }

    auto game_over = [&] { return P >= 2 ? g.alive_players() <= 1 : g.alive_players() == 0; };
    while(g.turn < cfg.max_turns && !game_over()) {
        g.turn++;
        std::cout << "TURN " << g.turn << "\n";
        for(int p = 0; p < P; ++p) {
            if(g.pl[p].eliminated) continue;
            string fr = g.frame(p);
            std::cout << "FRAME " << p << " " << fr.size() << "\n" << fr;
        }
        std::cout << "FRAMES_DONE\n" << std::flush;

        vector<TurnInput> in(P);
        for(int p = 0; p < P; ++p) {
            if(g.pl[p].eliminated) continue;
            if(!std::getline(std::cin, line)) return 1;
            if(!line.empty() && line.back() == '\r') line.pop_back();
            // Format: "OK <ms> <cmds>" | "TIMEOUT <ms>" | "ELIM <reason>"
            if(line.rfind("OK ", 0) == 0) {
                std::istringstream ss(line.substr(3));
                int ms = 0; ss >> ms;
                string rest;
                std::getline(ss, rest);
                if(!rest.empty() && rest[0] == ' ') rest.erase(0, 1);
                g.pl[p].answers++;
                g.pl[p].think_ms_total += ms;
                g.pl[p].think_ms_max = std::max(g.pl[p].think_ms_max, ms);
                in[p] = g.parse_commands(p, rest);
            } else if(line.rfind("TIMEOUT", 0) == 0) {
                g.pl[p].timeouts++;
                if(++g.pl[p].strikes > cfg.max_strikes) {
                    g.eliminate(p, "too many timeouts");
                } else {
                    g.pl[p].warn("timed out on turn " + std::to_string(g.turn) + " (strike " +
                                 std::to_string(g.pl[p].strikes) + "/" + std::to_string(cfg.max_strikes) + "); your rovers idled");
                }
            } else if(line.rfind("ELIM ", 0) == 0) {
                g.eliminate(p, line.substr(5));
            }
        }
        g.step(in);
        g.record_turn();
    }

    if(!replay_file.empty()) {
        std::ofstream f(replay_file);
        f << g.replay_json();
    }
    string res = g.result_json();
    if(!results_file.empty()) {
        std::ofstream f(results_file);
        f << res << "\n";
    }
    std::cout << "RESULT " << res << "\n" << std::flush;
    return 0;
}
'''
with open(os.path.join(ARENA_ENG, "engine_driver.cpp"), "w", encoding="utf-8") as f:
    f.write(driver_cpp)

# Compile engine_driver.exe
r = subprocess.run(
    ["g++", "-O2", "-std=c++14", "-o", "engine_driver.exe", "engine_driver.cpp"],
    cwd=ARENA_ENG,
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
    text=True,
)
print("Compile engine_driver:", r.returncode)
if r.stdout:
    print(r.stdout)
assert r.returncode == 0

# 4. Prepare starter_cpp, starter_python, v2_bot in arena/bots/
with open(os.path.join(V2_ENGINE, "starter_bots", "cpp", "bot.cpp"), "r", encoding="utf-8") as f:
    cpp_src = f.read()
cpp_src = cpp_src.replace(
    "auto [hx, hy] = vaults[me];",
    "int hx = vaults[me].first, hy = vaults[me].second;",
)
with open(os.path.join(STARTER_CPP_DIR, "bot.cpp"), "w", encoding="utf-8") as f:
    f.write(cpp_src)
r2 = subprocess.run(
    ["g++", "-O2", "-std=c++14", "-o", "bot.exe", "bot.cpp"],
    cwd=STARTER_CPP_DIR,
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
    text=True,
)
print("Compile starter_cpp:", r2.returncode)
if r2.stdout:
    print(r2.stdout)
assert r2.returncode == 0
with open(os.path.join(STARTER_CPP_DIR, "bot.cmd"), "w", encoding="utf-8") as f:
    f.write("bot.exe\n")

# Starter python from official starter kit zip
import zipfile
off_zip = r"C:\Users\subra\.gemini\antigravity\brain\1c9319d3-671c-4498-b956-c4bde5609f18\scratch\official_starter_kit.zip"
with zipfile.ZipFile(off_zip, "r") as z:
    with open(os.path.join(STARTER_PY_DIR, "bot.py"), "wb") as f:
        f.write(z.read("code-conquest-starter-kit/Engine/starter_bots/python/bot.py"))
with open(os.path.join(STARTER_PY_DIR, "bot.cmd"), "w", encoding="utf-8") as f:
    f.write("python3 bot.py\n")

# V2 bot
shutil.copy2(os.path.join(V2_ENGINE, "starter_bots", "python", "bot.py"), os.path.join(V2_BOT_DIR, "bot.py"))
shutil.copy2(os.path.join(V2_ENGINE, "starter_bots", "python", "bot.cmd"), os.path.join(V2_BOT_DIR, "bot.cmd"))

# 5. Verify all 20 maps in maps.json!
with open(os.path.join(V2_ENGINE, "maps", "maps.json"), "r", encoding="utf-8") as f:
    maps = json.load(f)["maps"]

exe = os.path.join(ARENA_ENG, "engine_driver.exe")
mismatches = 0
for m in maps:
    out = subprocess.check_output(
        [exe, "-s", str(m["seed"]), "--width", str(m["width"]), "--height", str(m["height"]), "--map-only"],
        text=True,
    ).strip()
    got = json.loads(out)
    ok = (got["ore"] == m["ore"] and got["rock_pct"] == m["rock_pct"] and got["mines"] == m["mines"] and got["oil"] == m["oil"])
    if not ok:
        mismatches += 1
    print(f"{m['id']} {m['width']}x{m['height']} s={m['seed']:3d} | ok={ok} | expected=({m['ore']},{m['rock_pct']},{m['mines']},{m['oil']}) got=({got['ore']},{got['rock_pct']},{got['mines']},{got['oil']}) portals={got['portals']}")

print("TOTAL MISMATCHES:", mismatches)
assert mismatches == 0
