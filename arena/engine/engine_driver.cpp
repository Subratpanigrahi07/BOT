// Windows/cross-platform headless match driver wrapping exact Game & Config.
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
