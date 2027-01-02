/* The stick's whole drive, behind its files: wait.c and table.c write to it. DriftOS, AGPL-3.0-only. */
#pragma once
#include <stddef.h>
#include <stdint.h>

#define SECTOR 512
#define SPACE 1040 /* the sectors before the partition that the wait can use */

int find_drive(const char* stick, char* drive, size_t size, uint32_t* start); /* and where the stick's partition begins */
int drive_open(const char* path);
int drive_size(int fd, uint64_t* bytes); /* 1: it has other sectors than these, -1: it does not say */
int drive_read(int fd, void* to, uint32_t sector, uint32_t sectors); /* memory at 4096 bytes each, as for drive_write() */
int drive_write(int fd, const void* from, uint32_t sector, uint32_t sectors, void* check);

static inline uint32_t get32(const uint8_t* from) { return from[0] | from[1] << 8 | from[2] << 16 | (uint32_t) from[3] << 24; }
static inline void put16(uint8_t* to, unsigned value) { to[0] = (uint8_t) value, to[1] = (uint8_t) (value >> 8); }
static inline void put32(uint8_t* to, uint32_t value) { put16(to, value & 0xffff), put16(to + 2, value >> 16); }
