/* (stereo port) Every cutscene can be skipped, by holding the button as the game's own skip screen asks. The game's skip
   screen (UIEventSkipScreen) offers to skip any event whose setting list does not hold the component
   Event/EventSetting/EventSettingComponent/SkipSetting/DisableSkip.engine__event__SkipSetting.bgyml, a BYML of one entry
   {IsDisableSkip: true}. Three events list it: the opening in the forest (the new game's story movie and Navi waking
   Link), the staff credits and the title scene, so those alone cannot be skipped. That file is served with the value false
   (the same 56 bytes, so the resource size table keeps its entry), and those three skip like every other cutscene, through
   the game's own skip edge (the opening's is the one the Gameplay tab's Skip opening takes: game-core's session.rs).

   Ported from Hookshot's host/event_skip.c (GPL-3.0, the stereo port's Hookshot branch); the idea and the BYML's layout are
   Rekarina's (tools/make_oot_prompts.py skip_setting, GPL-3.0).

   The copy is made from the player's own file (the RomFS, through the build's index or a dump folder), at its first open,
   into the game folder's cache/event_skip/; a file whose layout is not the one expected (a BYML whose root dictionary holds
   the bool IsDisableSkip), or one already false, is left as the game's. A mod's own file for the path wins (OpenFile's
   overlay found it first: the path is no longer the RomFS's). HOS_SKIP_ANY_EVENT=0: the three keep the game's setting.
   Nothing is written to the player's files. tests/test_event_skip.py compiles hos_event_skip_byml on its own. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifndef HOS_EVENT_SKIP_TEST
#include "hos.h"
#include "hos_paths.h"
#include "romfs.h"
#include "../gpu/vk/compat/longshot_env.h"
#define WIN32_LEAN_AND_MEAN
#include <windows.h>   /* (linux: host/posix's) */
#endif

#define SKIP_PATH "Event/EventSetting/EventSettingComponent/SkipSetting/DisableSkip.engine__event__SkipSetting.bgyml"

static uint32_t rd24(const uint8_t *p) { return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16; }
static uint32_t rd32(const uint8_t *p) { return rd24(p) | (uint32_t)p[3] << 24; }

/* The BYML's IsDisableSkip set false in place: 1 when it was true and is now false, 0 when the layout is not the one
   expected or it was false already (the file then stays the game's) */
int hos_event_skip_byml(uint8_t *d, size_t n) {
    if (n < 16 || d[0] != 'Y' || d[1] != 'B') return 0;
    const uint32_t keys_at = rd32(d + 4), root_at = rd32(d + 12);
    if ((uint64_t)keys_at + 4 > n || (uint64_t)root_at + 4 > n || d[keys_at] != 0xC2 || d[root_at] != 0xC1) return 0;
    const uint32_t nkeys = rd24(d + keys_at + 1), count = rd24(d + root_at + 1);
    if (keys_at + 4 + 4ull * nkeys > n || root_at + 4 + 8ull * count > n) return 0;
    for (uint32_t i = 0; i < count; i++) {
        uint8_t *e = d + root_at + 4 + 8 * i;
        const uint32_t key = rd24(e);
        if (key >= nkeys || e[3] != 0xD0) continue;   /* (0xD0: a bool) */
        const uint64_t at = (uint64_t)keys_at + rd32(d + keys_at + 4 + 4 * key);
        static const char name[] = "IsDisableSkip";
        if (at + sizeof name > n || memcmp(d + at, name, sizeof name)) continue;   /* (its terminator too) */
        if (!rd32(e + 4)) return 0;   /* (skippable already) */
        memset(e + 4, 0, 4);
        return 1;
    }
    return 0;
}

#ifndef HOS_EVENT_SKIP_TEST
/* Whether guest (the game's path, `content:/Event/...`) names the skip setting's file, its letters in any case */
static int is_skip_file(const char *guest) {
    const char *at = guest ? strstr(guest, ":/") : NULL;
    if (!at) return 0;
    at += 2;
    while (*at == '/') at++;
    return !_stricmp(at, SKIP_PATH);
}

/* OpenFile's host path for the skip setting's file (host/nn_fs.c, beside hos_stand_in_damaged): path, the RomFS's file it
   resolved to, becomes the copy in cache/event_skip/ with IsDisableSkip false: 1 with path rewritten, 0 left as it is */
int hos_event_skip_stand_in(const char *guest, char *path, size_t cap) {
    if (!is_skip_file(guest) || !path) return 0;
    extern const char *hos_fs_romfs_rel(const char *path);   /* (nn_fs.c: NULL for a path outside the RomFS: a mod's) */
    const char *rel = hos_fs_romfs_rel(path);
    if (!rel) return 0;
    static volatile LONG state = 0;   /* (0 not made yet, 1 made, -1 left as the game's) */
    static char made[MAX_PATH];
    if (state < 0) return 0;
    if (state == 0) {
        if (!env_on_or("HOS_SKIP_ANY_EVENT", 1)) {
            hos_log("events: HOS_SKIP_ANY_EVENT=0: the opening, the credits and the title scene keep the game's no-skip setting");
            InterlockedExchange(&state, -1);
            return 0;
        }
        char game[MAX_PATH];
        const DWORD len = hos_game_path_a(game, MAX_PATH);
        char *const slash = len ? (strrchr(game, 92) ? strrchr(game, 92) : strrchr(game, 47)) : NULL;   /* (linux: '/') */
        size_t n = 0;
        uint8_t *data = hos_romfs_read(rel, &n, 4096);
        if (!slash || !data || !hos_event_skip_byml(data, n)) {
            hos_log("events: %s left as the game's (not read, or not the layout expected, or skippable already)", SKIP_PATH);
            free(data);
            InterlockedExchange(&state, -1);
            return 0;
        }
        slash[1] = 0;
        char dir[MAX_PATH];
        snprintf(dir, sizeof dir, "%scache", game);
        CreateDirectoryA(dir, NULL);   /* (made at the start, longshot-game's layout.rs; again here if it was deleted since) */
        snprintf(dir, sizeof dir, "%scache/event_skip", game);
        CreateDirectoryA(dir, NULL);
        snprintf(made, sizeof made, "%s/disableskip.bgyml", dir);
        FILE *w = fopen(made, "wb");
        const int ok = w && fwrite(data, 1, n, w) == n;
        if (w) fclose(w);
        free(data);
        if (!ok) {
            hos_log("events: %s could not be written: the three unskippable cutscenes stay so", made);
            InterlockedExchange(&state, -1);
            return 0;
        }
        hos_log("events: every cutscene can be skipped by holding the button (%s <- %s; HOS_SKIP_ANY_EVENT=0: as the game has it)",
                SKIP_PATH, made);
        InterlockedExchange(&state, 1);
    }
    if (strlen(made) >= cap) return 0;
    snprintf(path, cap, "%s", made);
    return 1;
}
#endif
