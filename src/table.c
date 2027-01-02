/* A stick that a Mac formatted with a GUID Partition Map gets a plain table, and keeps its files.
 *
 * Such a stick has a small hidden partition in front of the one with the files. The unit puts both in the same folder and sees
 * the one that came last, so a menu comes up by luck. And the wait (wait.c) needs an empty space before the only partition.
 *
 * The files do not care: their partition stays where it is, and only the table in front of it is written anew, as a Master
 * Boot Record with that one partition. The hidden one goes. It is empty on a stick, but the unit may have seen it instead of
 * the right one and saved something there, so its folders are read first, and a single file in them leaves the stick as it is.
 *
 * The order: the old table goes to OLD_TABLE on the stick. Then the first sector is written. With it the stick is a plain
 * one: nobody reads a GUID table without its mark in there. Before that write it is what it was. Only then the rest of the old
 * table and the start of the hidden partition are emptied, the table's own first sector last, which says at the next start
 * that a cut left something to do.
 *
 * DriftOS, AGPL-3.0-only. */
#include "drive.h"
#include "install/install.h"

#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <zlib.h>

#define OLD_TABLE OWN "/partition-table.bin"
#define HEAD 34 /* sectors: the first one, the table's own, and 128 entries */
#define ENTRY 128
#define MOST_CLUSTERS 2000 /* of the hidden partition's folders */

static const uint8_t EFI[16] = {0x28, 0x73, 0x2a, 0xc1, 0x1f, 0xf8, 0xd2, 0x11, 0xba, 0x4b, 0x00, 0xa0, 0xc9, 0x3e, 0xc9, 0x3b};
static const uint8_t RESERVED[16] = {0x16, 0xe3, 0xc9, 0xe3, 0x5c, 0x0b, 0xb8, 0x4d, 0x81, 0x7d, 0xf9, 0x2d, 0xf0, 0x02, 0x15, 0xae};
static const uint8_t DATA[16] = {0xa2, 0xa0, 0xd0, 0xeb, 0xe5, 0xb9, 0x33, 0x44, 0x87, 0xc0, 0x68, 0xb6, 0xb7, 0x26, 0x99, 0xc7};

static uint64_t get64(const uint8_t* from) { return get32(from) | (uint64_t) get32(from + 4) << 32; }
static unsigned get16(const uint8_t* from) { return from[0] | from[1] << 8; }

static int is_empty(const uint8_t* from, size_t size)
{
    while (size && ! *from)
        from++, size--;
    return ! size;
}

static void* sectors_of_memory(uint32_t sectors)
{
    void* memory = NULL;
    return posix_memalign(&memory, 4096, (size_t) sectors * SECTOR) == 0 ? memset(memory, 0, (size_t) sectors * SECTOR) : NULL;
}

/* ---- the hidden partition ---- */
typedef struct
{
    int fd;
    uint32_t table, data, cluster, last; /* sectors of the drive, sectors a cluster, its last cluster */
    int left;                            /* clusters that may still be read */
} Fat;

/* Whether there is a file in this folder or one below: 0 is sure, all else counts as one */
static int has_a_file(Fat* fat, uint32_t at, int depth)
{
    int found = 0;
    uint8_t *const folder = sectors_of_memory(fat->cluster), *const table = sectors_of_memory(1);
    while (! found && at >= 2 && at < 0x0ffffff8)
    {
        if (! folder || ! table || at > fat->last || depth > 8 || fat->left-- <= 0 ||
            drive_read(fat->fd, folder, fat->data + (at - 2) * fat->cluster, fat->cluster) != 0 ||
            drive_read(fat->fd, table, fat->table + at / 128, 1) != 0)
        {
            found = 1;
            break;
        }
        int ends = 0;
        for (const uint8_t* e = folder; ! found && ! ends && e < folder + fat->cluster * SECTOR; e += 32)
            if (! *e)
                ends = 1;
            else if (*e != 0xe5 && *e != '.' && ! (e[11] & 0x08)) /* not one that is gone, the folder itself, or a name */
                found = e[11] & 0x10 ? has_a_file(fat, get16(e + 26) | (uint32_t) get16(e + 20) << 16, depth + 1) : 1;
        at = ends ? 0x0fffffff : get32(table + at % 128 * 4) & 0x0fffffff;
    }
    free(folder), free(table);
    return found || at < 2;
}

static int is_unused(int fd, uint32_t start, uint32_t count)
{
    uint8_t* const b = sectors_of_memory(1);
    int unused = 0;
    if (b && drive_read(fd, b, start, 1) == 0)
    {
        const uint32_t cluster = b[13], reserved = get16(b + 14), tables = b[16], length = get32(b + 36);
        const uint64_t data = reserved + (uint64_t) tables * length;
        if (is_empty(b, SECTOR))
            unused = 1; /* never formatted */
        else if (b[510] == 0x55 && b[511] == 0xaa && ! memcmp(b + 82, "FAT32", 5) && get16(b + 11) == SECTOR && cluster &&
                 ! (cluster & (cluster - 1)) && reserved && tables && length && ! get16(b + 17) && data < count)
        {
            Fat fat = {fd, start + reserved, start + (uint32_t) data, cluster, (uint32_t) ((count - data) / cluster) + 1, MOST_CLUSTERS};
            unused = fat.last / 128 < length && ! has_a_file(&fat, get32(b + 44) & 0x0fffffff, 0);
        }
    }
    free(b);
    return unused;
}

/* ---- the table ---- */
/* NULL: `head` is a GUID table with one partition for files, from `start`, which is the stick's. "": it is none. Else what is
 * in the way. */
static const char* read_table(int fd, uint64_t sectors, uint8_t* head, uint32_t mounted, uint32_t* start, uint32_t* count)
{
    uint8_t own[SECTOR];
    const uint8_t *const first = head, *const header = head + SECTOR, *const entries = header + SECTOR;
    if (first[510] != 0x55 || first[511] != 0xaa || first[450] != 0xee || ! is_empty(first + 462, 48) || memcmp(header, "EFI PART", 8) != 0)
        return "";
    memcpy(own, header, SECTOR), put32(own + 16, 0);
    const uint32_t size = get32(header + 12), number = get32(header + 80);
    if (size < 92 || size > SECTOR || crc32(0, own, size) != get32(header + 16) || get64(header + 24) != 1 || get64(header + 72) != 2 ||
        get32(header + 84) != ENTRY || ! number || number > 128 || crc32(0, entries, number * ENTRY) != get32(header + 88))
        return "its table is damaged, or of a kind that is not known here";
    *count = 0;
    for (const uint8_t* e = entries; e < entries + number * ENTRY; e += ENTRY)
    {
        const uint64_t from = get64(e + 32), to = get64(e + 40);
        if (is_empty(e, 16) || ! memcmp(e, RESERVED, 16))
            continue;
        if (from < HEAD || to < from || to >= sectors)
            return "a partition is larger than the stick";
        if (! memcmp(e, EFI, 16))
        {
            if (to > 0xffffffff || ! is_unused(fd, (uint32_t) from, (uint32_t) (to - from + 1)))
                return "there is something on its hidden partition";
            continue;
        }
        if (*count || memcmp(e, DATA, 16) != 0)
            return *count ? "it has more than one partition for files" : "its partition is of another kind";
        if (to > 0xffffffff)
            return "it is too large for a plain table";
        *start = (uint32_t) from, *count = (uint32_t) (to - from + 1);
    }
    return ! *count ? "it has no partition for files" : *start != mounted ? "the unit sees another partition of it" : NULL;
}

/* What is left of the old table goes: nobody reads it any more, but the wait needs the space. */
static int empty_space(int fd, uint64_t sectors, uint32_t start, uint8_t* zeros, uint8_t* check)
{
    const uint32_t end = start < SPACE ? start : SPACE;
    memset(zeros, 0, (size_t) SPACE * SECTOR);
    if (end > HEAD && drive_write(fd, zeros, HEAD, end - HEAD, check) != 0)
        return -1;
    if (sectors <= 0xffffffff && drive_read(fd, check, (uint32_t) (sectors - 1), 1) == 0 && ! memcmp(check, "EFI PART", 8) &&
        drive_write(fd, zeros, (uint32_t) (sectors - 1), 1, check) != 0) /* its copy at the end */
        return -1;
    return drive_write(fd, zeros, 2, HEAD - 2, check) != 0 || drive_write(fd, zeros, 1, 1, check) != 0 ? -1 : 0;
}

/* A cut came between the two: the first sector is a plain one, and behind it is the table that was saved. */
static int is_left_over(const char* stick, const uint8_t* head, uint32_t mounted)
{
    Path path;
    size_t size = 0;
    if (head[510] != 0x55 || head[511] != 0xaa || head[450] != 0x0c || get32(head + 454) != mounted || ! is_empty(head + 462, 48) ||
        memcmp(head + SECTOR, "EFI PART", 8) != 0)
        return 0;
    char* old = join(path, stick, OLD_TABLE) == 0 ? read_text(path, HEAD * SECTOR, &size) : NULL;
    const int is = old && size == HEAD * SECTOR && ! memcmp(old + SECTOR, head + SECTOR, SECTOR);
    free(old);
    return is;
}

static int save_table(const char* stick, const uint8_t* head)
{
    Path folder, path;
    return join(folder, stick, OWN) != 0 || join(path, stick, OLD_TABLE) != 0 || make_folders(folder) != 0 ||
                   replace_file(path, head, HEAD * SECTOR) != 0
               ? -1
               : 0;
}

static int look(const char* stick, int fd, uint32_t mounted, int yes)
{
    uint64_t bytes = 0;
    uint32_t start = 0, count = 0;
    uint8_t *const head = sectors_of_memory(HEAD + 2 * 8 + 2 * SPACE), *const first = head ? head + 40 * SECTOR : NULL;
    uint8_t *const zeros = head ? head + 48 * SECTOR : NULL, *const check = head ? zeros + SPACE * SECTOR : NULL;
    int result = TABLE_FINE;
    if (! head || drive_size(fd, &bytes) != 0 || bytes / SECTOR < HEAD || drive_read(fd, head, 0, HEAD) != 0)
        return free(head), TABLE_FINE;
    const uint64_t sectors = bytes / SECTOR;
    if (is_left_over(stick, head, mounted))
    {
        result = empty_space(fd, sectors, mounted, zeros, check) == 0 ? TABLE_NEW : TABLE_FINE;
        boot_log("the stick's old table %s", result == TABLE_NEW ? "is gone now" : "is still there: the stick does not take it");
        return free(head), result;
    }
    const char* why = read_table(fd, sectors, head, mounted, &start, &count);
    if (! why && ! yes)
        result = TABLE_OLD, boot_log("the stick has a GUID Partition Map, and can get a plain table");
    else if (! why)
    {
        memcpy(first, head, SECTOR), memset(first + 446, 0, 64);
        memcpy(first + 446, "\0\xfe\xff\xff\x0c\xfe\xff\xff", 8), put32(first + 454, start), put32(first + 458, count);
        if (save_table(stick, head) != 0)
            why = "the old table could not be saved on the stick";
        else if (drive_write(fd, first, 0, 1, check) != 0)
            why = drive_write(fd, head, 0, 1, check) != 0 ? "the stick does not take it, nor its old first sector" : "the stick does not take it";
        else
        {
            result = TABLE_NEW;
            boot_log("the stick has a plain table now: one partition, and its files as they were. The old one is " OLD_TABLE);
            if (empty_space(fd, sectors, start, zeros, check) != 0)
                boot_log("the rest of the old table is still there: the stick does not take it");
        }
    }
    if (why && *why)
        boot_log("the stick has a GUID Partition Map, and keeps it: %s", why);
    return free(head), result;
}

int stick_table(const char* stick, int yes)
{
    Path drive;
    uint32_t start = 0;
    if (unit()->id != UNIT_SP16 || stick_is_closed() || find_drive(stick, drive, sizeof drive, &start) != 0 || ! start)
        return TABLE_FINE;
    sync_stick(); /* what the unit wrote on the hidden partition is read from the drive */
    const int fd = drive_open(drive);
    if (fd < 0)
        return TABLE_FINE;
    const int result = look(stick, fd, start, yes);
    close(fd);
    return result;
}
