/* bootmenu: the boot launcher's program. runner.sh runs it a command at a time and starts the programs.
 *
 *   bootmenu menu --stick DIR --choice FILE [--start power-on|plugged-in|again] [--power-mark FILE] [--message TEXT]
 *       Shows the menu, stops the unit's own software, installs what is in the stick's `updates` and lets the user pick a
 *       program. One starts by itself after a while (--start again: none does). Exit 0: FILE says what to start.
 *       1: nothing. 6: the stick is gone. 76: POWER is off; the caller switches the unit off.
 *   bootmenu choose --stick DIR --choice FILE ID       the same without a menu
 *   bootmenu list --stick DIR | install --stick DIR    what it finds | only the updates
 *   bootmenu table [yes] --stick DIR                   table.c: 1: a GUID table that can be a plain one, 2: it is one now
 *   bootmenu wait --stick DIR                          wait.c: as the menu does it. 1: this stick cannot have it
 *   bootmenu load TO FOLDER                            load.c
 *   bootmenu linux DIR FOLDER                           linux.c
 *   bootmenu screen-off | stop-stock | wake-backlight | cursor-off SECONDS
 *   bootmenu --power                                   0: POWER is off. 2: on. 1: it cannot be read
 *   bootmenu --standby [--keep-timer | --check-power | --panel-power FILE | --panel-software FILE]      panel.c
 *
 * The order of a start is EMBER16's (boot/ember16boot.c, Copyright (C) 2026 the EMBER16 authors, AGPL-3.0). POWER and the
 * settings are from the freesp16 boot menu (GPL-3.0-or-later). DriftOS changed the look, and added icons, touch and HOME. */
#include "animation/animation.h"
#include "install/install.h"

#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <time.h>
#include <unistd.h>

#ifndef LAUNCHER_ID /* build.sh says which source this is */
#define LAUNCHER_ID "unknown"
#endif
#define SETTINGS_FILE "/root/data/Toraiz_SP16.dat" /* the official software's own */
#define LINUX_COUNTDOWN 5 /* at least, for a program that brings another Linux */

#define TEXT 0xe6e8ec
#define DIM 0x8b9099
#define DARK 0x15171b

double boot_now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double) t.tv_sec + (double) t.tv_nsec / 1e9;
}

void boot_log(const char* fmt, ...)
{
    va_list args;
    char line[600];
    va_start(args, fmt);
    vsnprintf(line, sizeof line, fmt, args);
    va_end(args);
    fprintf(stderr, "[bootmenu] %s\n", line);
}

const char* session_folder(void)
{
    const char* session = getenv("BM_SESSION");
    return session && *session ? session : "/dev/bootmenu";
}

static char message[256]; /* something to tell, over the programs */
static int message_waits;  /* and something to do about it, so nothing starts by itself */
static int message_warns;  /* something to do about it another time: the countdown goes on */
static Notes notes;
static int no_wait; /* this stick cannot have what lets it stay in at power-on */
#define TABLE_ASKED LAUNCHER_FOLDER "/partition-table.asked" /* not now: not again on this stick */
static int is_one_now; /* it had two partitions, and table.c left one */
static int leaving; /* EXIT_POWER: POWER is off. EXIT_GONE: the stick is gone. The menu ends with it */
#define EXIT_GONE 6
static Picture* icons[MAX_PROGRAMS]; /* in the size of a row's */
static char working[300]; /* what draw_working() has on the screen, "" for another page */

static void forget_icons(void)
{
    for (int i = 0; i < MAX_PROGRAMS; i++)
        picture_free(icons[i]), icons[i] = NULL;
}
static void load_icons(void)
{
    forget_icons();
    for (int i = 0; i < program_count; i++)
        icons[i] = picture_fit(program_icon(&programs[i]), theme.icon ? theme.icon : 1);
}

/* ---- input: the panel, or on a PC the letters of $BOOTMENU_KEYS, one for each look. From a w on nothing comes. t and r,
 * each with three digits for x and three for y: a finger touches the screen, and leaves it ---- */
#ifdef BM_HOST
static const char* keys;
static const char* keys_left(void)
{
    if (! keys && ! (keys = getenv("BOOTMENU_KEYS")))
        keys = "";
    return *keys && *keys != 'w' ? keys++ : keys;
}
static int key_waiting;
#endif

static int next_input(InputEvent* out, int max)
{
#ifdef BM_HOST
    const char key = key_waiting ? (char) key_waiting : *keys_left();
    key_waiting = 0;
    (void) max;
    *out = (InputEvent) {IN_TURN, 1, 0, 0};
    switch (key)
    {
        case 'd': return 1;
        case 'u': out->value = -1; return 1;
        case 'p': out->kind = IN_PUSH; return 1;
        case 'b': out->kind = IN_BACK; return 1;
        case 'h': out->kind = IN_HOME; return 1;
        case 't':
        case 'r':
            out->kind = key == 't' ? IN_TOUCH_DOWN : IN_TOUCH_UP;
            if (sscanf(keys, "%3d%3d", &out->x, &out->y) == 2)
                keys += 6;
            return 1;
        case 'o': leaving = EXIT_POWER; return 0;
        case 0: return -1; /* nothing comes any more */
        default: return 0;
    }
#else
    static double opened, off_since, looked;
    static const char* stick;
    const double now = boot_now();
    struct stat st;
    if (! panel_is_open() && now - opened >= 1) /* it did not open: POWER and every button hang on it */
    {
        char info[200];
        opened = now;
        if (panel_open(info, sizeof info) == 0)
            boot_log("%s", info);
    }
    screen_keep();
    const int n = panel_poll(out, max);
    for (int i = 0; i < n; i++)
        if (out[i].kind == IN_POWER)
            leaving = EXIT_POWER;
    /* Switched off before the first menu came up: there is no reading of "on" to compare with, so it has to stay off for
     * a second. */
    if (! panel_power_off())
        off_since = 0;
    else if (off_since == 0)
        off_since = now;
    else if (now - off_since > 1)
        leaving = EXIT_POWER;
    if (now - looked > 0.5)
    {
        looked = now;
        if (! stick)
            stick = getenv("BM_STICK");
        if (! leaving && stick && stat(stick, &st) != 0)
            leaving = EXIT_GONE;
    }
    return leaving ? 0 : n;
#endif
}

/* A finger that leaves counts for the thing it came down on. `same`: it is still there. If not, it may have slipped over an
 * edge: on the unit a tap can end 20 to 30 pixels from where it began. */
#define SLIP 30
static int is_tap(const InputEvent* down, const InputEvent* up, int same)
{
    const int x = up->x - down->x, y = up->y - down->y;
    return same || x * x + y * y <= SLIP * SLIP;
}

static int stick_is_read(void);

/* ---- pictures ---- */
static void draw_working(const char* what, int permille)
{
    static double last;
    static int drawn;
    const int bar = 8 + 312 * permille / 1000;
    InputEvent dropped[16];
#ifdef BM_HOST
    if (! key_waiting && (key_waiting = *keys_left()) == 'o')
        leaving = EXIT_POWER;
    (void) dropped;
#else
    (void) next_input(dropped, 16);
#endif
    if (leaving) /* the next start goes on where this one stops, as after a power cut */
    {
        if (leaving == EXIT_POWER && stick_is_read())
            panel_power_hung();
        _exit(leaving);
    }
    /* Drawing takes time from the work: only when it looks different, and five times a second at most */
    if (! strncmp(what, working, sizeof working - 1) && (bar == drawn || (permille < 1000 && boot_now() - last < 0.2)))
        return;
    snprintf(working, sizeof working, "%s", what);
    last = boot_now(), drawn = bar;
    draw_fill(0, 0, SCREEN_W, SCREEN_H, 0xff101010);
    draw_text(FONT_TITLE, what, SCREEN_W / 2, 212, 740, 1, TEXT);
    draw_box(240, 250, 320, 8, 4, 0xff2a2e36);
    draw_box(240, 250, bar, 8, 4, 0xffe6e8ec);
    draw_text(FONT_SMALL, "Leave the USB stick in", SCREEN_W / 2, 296, 740, 1, DIM);
    screen_present();
}

/* Three sliders, where a program has its icon */
static void draw_settings_icon(int x, int y, int on)
{
    static const int knob[] = {24, 10, 18};
    for (int i = 0; i < 3; i++)
    {
        draw_box(x + 6, y + 9 + i * 10, 28, 3, 1, on ? 0xff4a4f58 : 0xff8b9099);
        draw_box(x + knob[i], y + 6 + i * 10, 8, 9, 3, on ? 0xff15171b : 0xffe6e8ec);
    }
}

/* The list ends with the settings, unless bootmenu.conf leaves them out. Something always is in it. */
static int last_row(void) { return program_count - ! (settings.show_settings || ! program_count); }

static void write_text(int font, const char* s, int x, int y, int max, int align, uint32_t argb)
{
    if (argb >> 24)
        draw_text(font, s, x, y, max, align, argb & 0xffffff);
}

/* `chosen`: the look of the chosen row, or NULL for another row */
static void draw_row(int place, int y, const Theme* chosen)
{
    static const Program page = {.name = "Settings", .description = "What starts by itself, and when"};
    const Theme* t = &theme;
    const Program* p = place < program_count ? &programs[place] : &page;
    const int h = t->row_h - t->gap, middle = y + h / 2, right = t->x + t->w - 18, left = t->x + 8;
    const int x = t->icon ? left + t->icon + 16 : left + 12, version = t->w >= 400 ? 130 : 0;
    const int two = *p->description && h >= 44; /* lines */
    const uint32_t text = chosen ? chosen->selected_text : t->text, dim = chosen ? chosen->selected_dim : t->dim;
    draw_box(t->x, y, t->w, h, 8, chosen ? chosen->selected : t->row);
    if (p != &page && t->icon)
        draw_icon(p, icons[place], left, y + (h - t->icon) / 2, t->icon);
    else if (t->icon >= 28)
        draw_settings_icon(left + (t->icon - 40) / 2, y + (h - 40) / 2, chosen != NULL);
    write_text(FONT_NAME, p->name, x, two ? middle - 3 : middle + text_capital(FONT_NAME) / 2, right - version - x, 0, text);
    if (two)
        write_text(FONT_SMALL, p->description, x, middle + 17, right - version - x, 0, dim);
    if (version)
        write_text(FONT_BODY, p->version, right, middle + text_capital(FONT_BODY) / 2, version, 2, dim);
}

/* What the menu has to tell stands on a dark strip when there is a theme, whatever that has there. */
static void draw_message(const char* text, uint32_t rgb)
{
    if (theme.from_stick)
        draw_box(20, theme.bottom - 21, 760, 31, 6, 0xe0101010);
    draw_text(FONT_BODY, text, 32, theme.bottom, 736, 0, rgb);
}

static void draw_menu(int selected, int top, int seconds, int back)
{
    char line[300];
    const Theme* t = &theme;
    int its_own;
    const Picture* behind = theme_picture(selected, selected < program_count ? programs[selected].id : "settings", &its_own);
    /* A theme can leave the rows out and have a picture for each program. Without this one's its row is drawn as usual, or
     * nobody could see what is chosen. */
    const int unseen = ! its_own && t->selected >> 24 < 0x20 && t->selected_text >> 24 < 0x20;
    const int centre = t->x + t->w / 2, end = t->y + t->rows * t->row_h + 14;
    const int below = t->bottom + 20 < SCREEN_H - 6 ? t->bottom + 20 : end + 24 < t->bottom ? end : 0; /* 0: no room */
    *working = 0;
    draw_fill(0, 0, SCREEN_W, SCREEN_H, 0xff000000 | t->background);
    if (behind)
        draw_picture(behind, (SCREEN_W - behind->w) / 2, (SCREEN_H - behind->h) / 2, behind->w, behind->h);
    write_text(FONT_TITLE, t->title, t->title_x, t->title_y, 0, 0, t->text);
    if (seconds > 0)
    {
        snprintf(line, sizeof line, "%s starts in %d", programs[selected].name, seconds);
        write_text(FONT_BODY, line, t->countdown_x, t->countdown_y, 400, 2, t->dim);
    }
    for (int row = 0; row < t->rows && top + row <= last_row(); row++)
        draw_row(top + row, t->y + row * t->row_h, top + row != selected ? NULL : unseen ? &usual_theme : t);
    if (top > 0)
        write_text(FONT_SMALL, "more above", centre, t->y - 6, 0, 1, t->dim);
    if (below && top + t->rows <= last_row())
        write_text(FONT_SMALL, "more below", centre, below, 0, 1, t->dim);
    if (back)
        draw_message("Push BACK again to start the Pioneer DJ software", 0xf0b35a);
    else if (*message)
        draw_message(message, message_waits || message_warns ? 0xf0b35a : TEXT);
    else
        write_text(FONT_SMALL, t->help, 32, t->bottom, 736, 0, t->dim);
    screen_present();
}

/* ---- the menu ---- */
static int programs_of_the_stick(void)
{
    int n = 0;
    for (int i = 0; i < program_count; i++)
        n += strcmp(programs[i].source, "official") != 0;
    return n;
}

static void look_at_stick(const char* stick, int again)
{
    install_all(stick, again, draw_working, &notes);
    programs_find(stick);
    if (again)
        theme_load(stick);
}

/* How the stick is mounted, from the kernel's list: statvfs() would count the free room, which can take long. `two`: the unit
 * has put another partition of it in the same folder. Only the last one is seen, and which one that is can differ from start
 * to start: without the one with autoexec.bin no menu comes up. A Mac adds a small, hidden one with a GUID partition map. */
static int read_only(const char* stick, int* two)
{
    char line[1024], folder[PATH_LEN], options[512], device[128], before[128] = "";
    int found = 0;
    FILE* f = fopen("/proc/mounts", "r");
    *two = 0;
    while (f && fgets(line, sizeof line, f))
        if (sscanf(line, "%127s %511s %*s %511s", device, folder, options) == 3 && ! strcmp(folder, stick))
        {
            found = ! strncmp(options, "ro", 2) && (! options[2] || options[2] == ',');
            *two |= *before && strcmp(before, device) != 0;
            memcpy(before, device, sizeof before);
        }
    if (f)
        fclose(f);
    return found;
}

/* EMBER16's USB STOP: the program has closed the stick, and the session has taken its log off it. */
static int is_closed_to_be_pulled(void)
{
    Path moved;
    return join(moved, session_folder(), "log_moved") == 0 && exists(moved);
}

#define SOME_STARTS "This stick has two partitions, so at some starts no menu comes up. See the guide."
#define NO_WAIT "At some starts with this stick in, no menu comes up. See the guide."
#define WRONG_ONE "This stick has two partitions, and the unit may see the wrong one. See the guide."

/* What there is to say, the most urgent first. `ended`: why the last program ended */
static void choose_message(const char* stick, const char* ended)
{
    char lost[sizeof message] = "";
    int alone, missing, two;
    const int closed = read_only(stick, &two), nothing = ! programs_of_the_stick();
    two = two && ! is_one_now;
    (void) programs_first(stick, &alone, &missing);
    if (missing)
        snprintf(lost, sizeof lost, "%.60s should start by itself but is not on this stick. %s", settings.start,
                 settings.show_settings ? "Choose another in Settings." : "See default= in bootmenu.conf.");
    const char* said = *notes.problem            ? notes.problem
                       : *ended                  ? ended
                       : nothing && two          ? WRONG_ONE
                       : nothing                 ? "No program on this stick. Put one's ZIP in the updates folder, then push HOME."
                       : missing                 ? lost
                       : ! closed                ? ""
                       : is_closed_to_be_pulled() ? "The stick can be pulled out now. To go on with it, start a program."
                                                  : "This stick is read-only: nothing can be saved on it.";
    message_waits = *said != 0;
    message_warns = (two || no_wait) && ! *said && ! *notes.news;
    snprintf(message, sizeof message, "%s", message_waits ? said : ! message_warns ? notes.news : two ? SOME_STARTS : NO_WAIT);
    if (two)
        boot_log("the unit has two partitions of the stick in one folder, and sees only the last one");
}

/* Yes or no, as a whole screen. -1: neither, the menu ends */
static int ask(const char* question, const char* more, const char* no, const char* yes, const char* hint)
{
    int answer = -1, down = -1;
    InputEvent finger = {IN_TOUCH_DOWN, 0, 0, 0};
    *working = 0;
    draw_fill(0, 0, SCREEN_W, SCREEN_H, 0xff101010);
    draw_text(FONT_TITLE, question, SCREEN_W / 2, 176, 740, 1, TEXT);
    draw_text(FONT_BODY, more, SCREEN_W / 2, 212, 740, 1, DIM);
    draw_box(170, 262, 220, 56, 8, 0xff1a1d22), draw_box(410, 262, 220, 56, 8, 0xffe6e8ec);
    draw_text(FONT_NAME, no, 280, 298, 200, 1, TEXT), draw_text(FONT_NAME, yes, 520, 298, 200, 1, DARK);
    draw_text(FONT_SMALL, hint, SCREEN_W / 2, 360, 740, 1, DIM);
    screen_present();
    while (answer < 0)
    {
        InputEvent e[16] = {{IN_TURN, 0, 0, 0}};
        const int n = next_input(e, 16);
        for (int i = 0; i < n && answer < 0; i++)
        {
            const int on = e[i].y < 262 || e[i].y >= 318 ? -1 : e[i].x >= 170 && e[i].x < 390 ? 0 : e[i].x >= 410 && e[i].x < 630 ? 1 : -1;
            if (e[i].kind == IN_PUSH || e[i].kind == IN_BACK)
                answer = e[i].kind == IN_PUSH;
            else if (e[i].kind == IN_TOUCH_DOWN)
                down = on, finger = e[i];
            else if (e[i].kind == IN_TOUCH_UP)
            {
                if (down >= 0 && is_tap(&finger, &e[i], on == down))
                    answer = down;
                down = -1;
            }
        }
        if (leaving || n < 0)
            return -1;
        if (n == 0)
            usleep(15000);
    }
    return answer;
}

/* Samples only go to the user's own folder when they say so. */
static void ask_about_samples(const char* stick, const char* ended)
{
    char line[300];
    Notes more;
    while (*notes.samples)
    {
        snprintf(line, sizeof line, "Add \"%s\" to your samples?", notes.pack);
        const int answer = ask(line, "It gets a folder of its own in Samples. Nothing there is replaced.", "Not now", "Add", "BACK: not now.  SELECT: add.");
        if (answer < 0)
            return;
        install_samples(stick, answer, draw_working, &notes);
        install_all(stick, 0, draw_working, &more); /* and the next pack */
        memcpy(notes.samples, more.samples, sizeof notes.samples), memcpy(notes.pack, more.pack, sizeof notes.pack);
        choose_message(stick, ended);
    }
}

/* A Mac's stick with its hidden partition (table.c): asked once for each stick, and done only after a yes. */
static void look_at_table(const char* stick)
{
    Path asked, folder;
    int table = stick_table(stick, 0);
    if (table == TABLE_OLD && join(asked, stick, TABLE_ASKED) == 0 && ! exists(asked))
    {
        const int answer = ask("This stick does not always start. Fix it?",
                               "It was formatted the way Macs do it. All your files stay. Leave the stick in.",
                               "Not now", "Fix it", "BACK: not now.  SELECT: fix it.");
        if (answer < 0)
            return;
        if (answer)
            table = stick_table(stick, 1);
        if (table != TABLE_NEW && join(folder, stick, LAUNCHER_FOLDER) == 0 && make_folders(folder) == 0)
            (void) replace_file(asked, "", 0);
        if (answer && table != TABLE_NEW)
            snprintf(notes.problem, sizeof notes.problem, "The stick could not be fixed, see " LAUNCHER_FOLDER "/log.txt");
    }
    if (table == TABLE_NEW)
    {
        is_one_now = 1; /* the unit goes on with both until the stick is pulled */
        if (! *notes.news)
            snprintf(notes.news, sizeof notes.news, "The stick is fixed, with all your files.");
    }
}

/* ---- the settings: what starts by itself, and when ---- */
#define SET_Y 84
#define SET_H 72
#define VALUE_X 392 /* the arrows and what is between them */
#define VALUE_W 384
#define ARROW_W 56
enum
{
    SET_PROGRAM,
    SET_POWER_ON,
    SET_PLUGGED_IN,
    SET_DONE,
    SET_ROWS
};

static struct
{
    volatile int state; /* 0 not counted yet, 1 counted, 2 cannot */
    double free, size;
} room;
static int counting;

/* On a thread of its own: on a large, full stick the kernel can look through its whole table for this. */
static void* count_room(void* stick)
{
    struct statvfs v;
    const int good = statvfs(stick, &v) == 0 && v.f_blocks;
    if (good)
        room.free = (double) v.f_bavail * (double) v.f_frsize, room.size = (double) v.f_blocks * (double) v.f_frsize;
    __sync_synchronize();
    room.state = good ? 1 : 2;
    return NULL;
}

/* default= as a place in the list: the last one used, none, then the programs. -1: one that is not on the stick */
static int start_place(const Settings* s)
{
    if (! *s->start || ! strcmp(s->start, "last") || ! strcmp(s->start, "default"))
        return 0;
    if (! strcmp(s->start, "none"))
        return 1;
    const int i = programs_resolve(s->start);
    return i >= 0 && i < program_count ? i + 2 : -1;
}

static void change_setting(Settings* s, int row, int by)
{
    static const int times[] = {0, 3, 5, 8, 10, 15, 20, 30, 60};
    if (row == SET_PROGRAM)
    {
        const int now = start_place(s);
        int place = now < 0 ? 0 : now + by;
        place = place < 0 ? 0 : place > program_count + 1 ? program_count + 1 : place;
        snprintf(s->start, sizeof s->start, "%s", place == 0 ? "last" : place == 1 ? "none" : programs[place - 2].id);
        return;
    }
    int* time = row == SET_POWER_ON ? &s->power_on_timeout : &s->timeout;
    int next = *time;
    for (size_t i = 0; i < sizeof times / sizeof *times; i++)
    {
        if (by < 0 && times[i] < *time)
            next = times[i];
        if (by > 0 && times[i] > *time)
        {
            next = times[i];
            break;
        }
    }
    *time = next;
}

static void draw_settings(const Settings* s, int selected, int editing)
{
    static const char* const names[] = {"Starts by itself", "Unit switched on, stick in", "Stick plugged in"};
    const int place = start_place(s), never = place == 1;
    char value[80];
    draw_fill(0, 0, SCREEN_W, SCREEN_H, 0xff101010);
    draw_text(FONT_TITLE, "Settings", 32, 48, 0, 0, TEXT);
    if (room.state == 1)
    {
        snprintf(value, sizeof value, "%.1f GB of %.0f GB free on the stick", room.free / 1e9, room.size / 1e9);
        draw_text(FONT_SMALL, value, SCREEN_W - 32, 46, 400, 2, room.free < 256e6 ? 0xf0b35a : DIM);
    }
    for (int row = 0; row < SET_ROWS; row++)
    {
        const int y = SET_Y + row * SET_H, on = row == selected, middle = y + (SET_H - 8) / 2;
        const int line = middle + text_capital(FONT_NAME) / 2;
        draw_box(24, y, SCREEN_W - 48, SET_H - 8, 8, on && ! editing ? 0xffe6e8ec : 0xff1a1d22);
        if (row == SET_DONE)
        {
            draw_text(FONT_NAME, "Done", SCREEN_W / 2, line, 0, 1, on ? DARK : TEXT);
            continue;
        }
        if (row == SET_PROGRAM)
            snprintf(value, sizeof value, "%s", place == 0  ? "The last one used"
                                                : place == 1 ? "Nothing"
                                                : place < 0  ? s->start
                                                             : programs[place - 2].name);
        else
        {
            const int seconds = row == SET_POWER_ON ? s->power_on_timeout : s->timeout;
            snprintf(value, sizeof value, never || ! seconds ? "The menu waits" : "After %d seconds", seconds);
        }
        const uint32_t colour = on && ! editing ? DARK : never && row != SET_PROGRAM ? DIM : TEXT;
        const uint32_t arrow = on && ! editing ? 0xffcfd3da : on ? 0xffe6e8ec : 0xff2a2e36;
        draw_text(FONT_NAME, names[row], 44, line, VALUE_X - 56, 0, on && ! editing ? DARK : TEXT);
        draw_box(VALUE_X, y + 6, ARROW_W, SET_H - 20, 6, arrow);
        draw_box(VALUE_X + VALUE_W - ARROW_W - 6, y + 6, ARROW_W, SET_H - 20, 6, arrow);
        draw_text(FONT_NAME, "<", VALUE_X + ARROW_W / 2, line, 0, 1, on ? DARK : TEXT);
        draw_text(FONT_NAME, ">", VALUE_X + VALUE_W - 6 - ARROW_W / 2, line, 0, 1, on ? DARK : TEXT);
        draw_text(FONT_BODY, value, VALUE_X + VALUE_W / 2 - 3, middle + text_capital(FONT_BODY) / 2, VALUE_W - 2 * ARROW_W - 24, 1, colour);
    }
    draw_text(FONT_SMALL, editing ? "Turn SELECT to change it, then push it." : "SELECT changes a line, or tap the arrows.  BACK keeps the changes and goes back.",
              32, 452, 736, 0, DIM);
    screen_present();
}

static void settings_page(const char* stick)
{
    Settings new = settings;
    int row = 0, editing = 0, changed = 1, down = 0, done = 0, counted = room.state;
    InputEvent finger = {IN_TOUCH_DOWN, 0, 0, 0};
    pthread_t thread;
    if (! counting && pthread_create(&thread, NULL, count_room, (void*) stick) == 0)
        pthread_detach(thread), counting = 1;
    while (! done && ! leaving)
    {
        InputEvent events[16] = {{IN_TURN, 0, 0, 0}};
        if (changed || counted != room.state)
            draw_settings(&new, row, editing);
        changed = 0, counted = room.state;
        const int n = next_input(events, 16);
        for (int i = 0; i < n && ! done; i++)
        {
            const InputEvent* e = &events[i];
            const int at = e->y >= SET_Y && e->x >= 24 && e->x < SCREEN_W - 24 ? (e->y - SET_Y) / SET_H : SET_ROWS;
            /* what is under the finger: 1 + the row, and 16 for its left or 32 for its right arrow */
            const int on = at >= SET_ROWS                   ? 0
                           : at == SET_DONE || e->x < VALUE_X ? at + 1
                           : e->x < VALUE_X + VALUE_W / 2   ? at + 17
                                                            : at + 33;
            changed = 1;
            switch (e->kind)
            {
                case IN_TURN:
                    if (editing)
                        change_setting(&new, row, e->value > 0 ? 1 : -1);
                    else
                        row = row + (e->value > 0) - (e->value < 0), row = row < 0 ? 0 : row >= SET_ROWS ? SET_ROWS - 1 : row;
                    break;
                case IN_PUSH:
                    done = row == SET_DONE, editing = ! done && ! editing;
                    break;
                case IN_BACK:
                    done = ! editing, editing = 0;
                    break;
                case IN_HOME: done = 1; break;
                case IN_TOUCH_DOWN:
                    down = on, finger = *e, editing = 0;
                    if (on)
                        row = at;
                    break;
                case IN_TOUCH_UP:
                    if (! down || ! is_tap(&finger, e, on == down))
                        down = 0;
                    if (down > 16)
                        change_setting(&new, row = (down - 1) % 16, down > 32 ? 1 : -1);
                    done = down == SET_DONE + 1;
                    down = 0;
                    break;
                case IN_POWER: break;
            }
        }
        if (n < 0)
            return;
        if (n == 0)
            usleep(15000);
    }
    /* Kept when POWER goes off here, too */
    if (leaving == EXIT_GONE || (! strcmp(new.start, settings.start) && new.timeout == settings.timeout &&
                                 new.power_on_timeout == settings.power_on_timeout))
        return;
    char why[80];
    if (settings_save(stick, &new, why, sizeof why) == 0)
        settings = new;
    message_waits = *why != 0, message_warns = 0;
    snprintf(message, sizeof message, *why ? "The settings were not saved: %s." : "The settings are saved.", why);
}

/* ---- the menu ---- */
static int can_start(int i, int alone)
{
    if (i < 0 || i >= program_count)
        return 0;
    const char* why = programs_refusal(i, getenv("BM_STICK"), alone);
    if (*why)
        snprintf(message, sizeof message, "%s", why), message_waits = 1;
    return ! *why;
}

static int first_row(int selected) { return selected < theme.rows ? 0 : selected - theme.rows + 1; }

/* The index of the choice, -1 for none. `seconds`: when the first one starts by itself, 0 for never. `alone` is set when it
 * did. */
static int run_menu(const char* stick, int seconds, int* alone)
{
    int may, missing, selected = programs_first(stick, &may, &missing), top = 0, back = 0, down = -1, changed = 1, shown = -1;
    InputEvent finger = {IN_TOUCH_DOWN, 0, 0, 0};
    double end = 0;
    if (seconds > 0 && may && program_count > 0 && can_start(selected, 1))
        end = boot_now() + (programs[selected].kernel == KERNEL_612 && seconds < LINUX_COUNTDOWN ? LINUX_COUNTDOWN : seconds);
    if (end > 0)
        boot_log("%s starts by itself in %.0f s", programs[selected].id, end - boot_now());
    load_icons();
    while (! leaving)
    {
        InputEvent events[16] = {{IN_TURN, 0, 0, 0}};
        const int left = end > 0 ? (int) (end - boot_now() + 0.999) : 0;
        if (end > 0 && left <= 0)
        {
            *alone = 1;
            return selected;
        }
        if (selected < top)
            top = selected;
        if (selected >= top + theme.rows)
            top = first_row(selected);
        if (changed || left != shown || theme_has_news())
            draw_menu(selected, top, left, back);
        changed = 0, shown = left;
        const int n = next_input(events, 16);
        for (int i = 0; i < n; i++)
        {
            const InputEvent* e = &events[i];
            const int row = e->y >= theme.y && e->x >= theme.x && e->x < theme.x + theme.w ? top + (e->y - theme.y) / theme.row_h : -1;
            const int on = row >= 0 && row < top + theme.rows && row <= last_row() ? row : -1;
            int start = 0;
            end = 0, changed = 1; /* any touch of the controls stops the countdown */
            if (e->kind != IN_BACK)
                back = 0;
            switch (e->kind)
            {
                case IN_TURN:
                    selected += e->value > 0 ? 1 : -1;
                    selected = selected < 0 ? 0 : selected > last_row() ? last_row() : selected;
                    break;
                case IN_PUSH: start = 1; break;
                case IN_BACK:
                    if (back)
                        return programs_resolve("official@official");
                    back = 1;
                    break;
                case IN_HOME:
                    look_at_stick(stick, 1);
                    choose_message(stick, "");
                    ask_about_samples(stick, "");
                    load_icons();
                    selected = programs_first(stick, &may, &missing), top = 0;
                    break;
                case IN_TOUCH_DOWN:
                    finger = *e;
                    if ((down = on) >= 0)
                        selected = on;
                    break;
                case IN_TOUCH_UP:
                    if (down >= 0 && is_tap(&finger, e, down == on))
                        selected = down, start = 1;
                    down = -1;
                    break;
                case IN_POWER: break;
            }
            if (start && selected == program_count)
            {
                settings_page(stick);
                break; /* what came with the push is not meant for the menu */
            }
            if (start && can_start(selected, 0))
                return selected;
        }
        if (n < 0 && end <= 0 && ! theme_reads() && ! theme_has_news())
            return -1;
        if (n <= 0)
            usleep(15000);
    }
    return -1;
}

static void open_controls(void)
{
    char info[200];
    if (panel_is_open())
        return;
    panel_calibrate("/root/data");
    if (panel_open(info, sizeof info) != 0)
        boot_log("no controls yet, trying again");
    boot_log("%s", info);
}

static int stick_is_read(void) /* by a thread of its own */
{
    return theme_reads() || (counting && ! room.state);
}

/* The kernel does not let the program go before its threads have their answer from the stick. So POWER is looked at until
 * then. When it goes off, the mark tells the runner not to wait for this program. */
static void wait_for_the_stick(void)
{
    InputEvent dropped[16];
    while (stick_is_read() && ! leaving)
    {
        (void) next_input(dropped, 16);
        usleep(15000);
    }
    if (leaving == EXIT_POWER && stick_is_read())
        panel_power_hung();
}

static int menu(const char* stick, const char* out, const char* start)
{
    char info[200], ended[sizeof message];
    int alone = 0, missing, choice, rc = 1;
    snprintf(ended, sizeof ended, "%s", message); /* from the runner */
    (void) setenv("BM_STICK", stick, 1);
    (void) screen_open();
    if (! stock_running()) /* or it answers POWER until it is stopped. Before the stick, which can stall */
        open_controls();
    programs_find(stick);
    theme_load(stick);
    load_icons();
    const int first = programs_first(stick, &alone, &missing);
    if (! screen_is_main() || ! stock_running()) /* else both would draw on the same plane until it has ended */
        draw_menu(first, first_row(first), 0, 0);
    if (stock_stop() < 0)
        boot_log("the unit's own software did not stop");
    (void) backlight_wake(SETTINGS_FILE, info, sizeof info);
    boot_log("%s", info);
    open_controls();
    look_at_stick(stick, 0);
    look_at_table(stick);
    no_wait = ! stick_wait(stick, settings.wait);
    choose_message(stick, ended);
    ask_about_samples(stick, ended);
    int seconds = ! strcmp(start, "again") || message_waits ? 0 : ! strcmp(start, "power-on") ? settings.power_on_timeout : settings.timeout;
    for (;;)
    {
        alone = 0, choice = run_menu(stick, seconds, &alone);
        if (choice < 0 || leaving || programs_choose(choice, stick, out, alone) == 0)
            break;
        /* What is official starts without a choice file, too */
        if (programs[choice].official)
        {
            choice = -1;
            break;
        }
        snprintf(message, sizeof message, "%.60s could not be started, see " LAUNCHER_FOLDER "/log.txt", programs[choice].name);
        message_waits = 1, seconds = 0;
    }
    wait_for_the_stick();
    panel_close();
    rc = leaving ? leaving : choice < 0;
    if (leaving)
        boot_log("%s", leaving == EXIT_POWER ? "POWER is off" : "the stick is gone");
    /* The unit's own software draws on the main plane. A program's start animation goes on from our picture, and at a
     * power-off it stays until the power goes. */
    screen_close(rc == 1 || rc == EXIT_GONE || (rc == 0 && ! strcmp(programs[choice].source, "official")));
    forget_icons();
    return rc;
}

static int usage(void)
{
    fputs("bootmenu: see README.md\n", stderr);
    return 2;
}

int main(int argc, char** argv)
{
    const char *command = argc > 1 ? argv[1] : "", *stick = "", *out = "", *id = "", *start = "plugged-in";
    setvbuf(stderr, NULL, _IOLBF, 0);
    if (! strcmp(command, "version")) /* build.sh looks for the words after the number, too */
        return printf("%s %d %s\n", LAUNCHER, LAUNCHER_VERSION, "launcher-id:" LAUNCHER_ID) < 0;
    if (! strcmp(command, "load"))
        return load_program(argc - 2, argv + 2);
    if (! strcmp(command, "linux"))
        return linux_start(argc - 2, argv + 2);
    if (! strcmp(command, "--power"))
        return panel_power_state();
    if (! strcmp(command, "screen-off"))
        return screen_give_back() != 0;
    if (! strcmp(command, "stop-stock"))
        return stock_stop() < 0;
    if (! strcmp(command, "keep-server")) /* started by stock_stop() */
        return server_keep();
    if (! strcmp(command, "start-stock"))
        return stock_start(argc > 2 ? argv[2] : "");
    if (! strcmp(command, "cursor-off"))
        return cursor_hide(argc > 2 ? atoi(argv[2]) : 0);
    if (! strcmp(command, "wake-backlight"))
    {
        char info[200];
        const int rc = backlight_wake(SETTINGS_FILE, info, sizeof info);
        boot_log("%s", info);
        return rc != 0;
    }
    if (! strcmp(command, "--standby"))
    {
        const char* how = argc > 2 ? argv[2] : "";
        const int power = ! strcmp(how, "--panel-power"), frame = power || ! strcmp(how, "--panel-software");
        const int check = ! strcmp(how, "--check-power"), keep = ! strcmp(how, "--keep-timer");
        if ((*how && ! frame && ! check && ! keep) || (frame && argc < 4))
            return usage();
        return panel_standby_now(frame || keep, frame ? argv[3] : NULL, power || check);
    }
    for (int i = 2; i < argc; i++)
        if (argv[i][0] != '-')
            id = argv[i];
        else if (i + 1 >= argc)
            return usage();
        else if (! strcmp(argv[i], "--stick"))
            stick = argv[++i];
        else if (! strcmp(argv[i], "--choice"))
            out = argv[++i];
        else if (! strcmp(argv[i], "--start"))
            start = argv[++i];
        else if (! strcmp(argv[i], "--power-mark"))
            panel_power_mark(argv[++i]);
        else if (! strcmp(argv[i], "--message"))
            snprintf(message, sizeof message, "%s", argv[++i]);
        else
            return usage();
    if (! *stick)
        return usage();
    if (! strcmp(command, "menu"))
        return menu(stick, out, start);
    use_stick(stick);
    if (! strcmp(command, "choose") && plan_waits(stick))
    {
        /* The program may be the one that is being replaced. Only the menu goes on with it: runner.sh keeps still then. */
        boot_log("%s has to wait: an update is not finished", id);
        return 3;
    }
    if (! strcmp(command, "install"))
    {
        programs_find(stick); /* and the settings */
        install_all(stick, 0, NULL, &notes);
        if (*id && *notes.samples) /* for the tests: `install yes` */
            install_samples(stick, ! strcmp(id, "yes"), NULL, &notes);
        printf("problem\t%s\nnews\t%s\nsamples\t%s\n", notes.problem, notes.news, notes.pack);
        return *notes.problem != 0;
    }
    programs_find(stick);
    if (! strcmp(command, "table")) /* for the tests: `table yes` */
        return stick_table(stick, ! strcmp(id, "yes"));
    if (! strcmp(command, "wait"))
        return ! stick_wait(stick, settings.wait);
    if (! strcmp(command, "list"))
        for (int i = 0; i < program_count; i++)
            printf("%s@%s\t%s\t%s\t%s\t%s\n", programs[i].id, programs[i].source, programs[i].name, programs[i].version,
                   programs[i].data, programs[i].exe);
    else if (! strcmp(command, "choose"))
    {
        const int i = programs_resolve(id);
        const char* why = i < 0 ? "not on this stick" : programs_refusal(i, stick, 1);
        if (*why)
            boot_log("%s: %s", id, why);
        return *why || programs_choose(i, stick, out, 1) != 0;
    }
    else
        return usage();
    return 0;
}
