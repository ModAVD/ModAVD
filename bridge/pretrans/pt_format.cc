/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
#include "pt_format.h"

#include <string.h>

namespace modavd_pt {

namespace {

constexpr uint8_t kMagic[8] = {'M', 'O', 'D', 'A', 'V', 'D', 'P', 'T'};
constexpr size_t kChecksumAt = 48;  // header offset of the checksum field

void Put16(uint8_t* p, uint16_t v) { memcpy(p, &v, 2); }
void Put32(uint8_t* p, uint32_t v) { memcpy(p, &v, 4); }
void Put64(uint8_t* p, uint64_t v) { memcpy(p, &v, 8); }
uint16_t Get16(const uint8_t* p) { uint16_t v; memcpy(&v, p, 2); return v; }
uint32_t Get32(const uint8_t* p) { uint32_t v; memcpy(&v, p, 4); return v; }
uint64_t Get64(const uint8_t* p) { uint64_t v; memcpy(&v, p, 8); return v; }

// Header:  0 magic[8]  8 version  12 header_bytes  16 translator_id[16]  32 n_modules
//          36 n_entries  40 created_ms  48 checksum  56 module_bytes  60 entry_bytes
// Module:  0 path_len(16)  2 build_id_len(8)  3 pad  4 n_entries  8 file_offset
//          16 file_size  24 mtime_ns  32 exec_lo  40 exec_hi  48 build_id[32]  80 path[256]
// Entry:   0 offset  4 first_seq  8 heavy_seq  12 flags

uint64_t Checksum(const uint8_t* data, size_t len) {
  static const uint8_t zero[8] = {};
  uint64_t h = Fnv1a64(data, kChecksumAt);
  h = Fnv1a64(zero, 8, h);
  return Fnv1a64(data + kChecksumAt + 8, len - kChecksumAt - 8, h);
}

}  // namespace

uint64_t Fnv1a64(const uint8_t* p, size_t n, uint64_t h) {
  for (size_t i = 0; i < n; ++i) {
    h ^= p[i];
    h *= 0x100000001b3ull;
  }
  return h;
}

const char* ParseErrorText(ParseError e) {
  switch (e) {
    case kParseOk: return "ok";
    case kParseTooShort: return "too short";
    case kParseBadMagic: return "bad magic";
    case kParseBadVersion: return "unknown version";
    case kParseBadSizes: return "sizes do not add up";
    case kParseBadChecksum: return "checksum mismatch";
    case kParseWrongTranslator: return "recorded with another translator build";
    case kParseBadModule: return "bad module record";
    case kParseBadEntry: return "bad entry";
    case kParseNoRoom: return "more entries than the buffer";
  }
  return "?";
}

bool ModuleWellFormed(const ModuleId& id) {
  if (id.path_len == 0 || id.path_len > kMaxPath || id.path[0] != '/') return false;
  if (id.path[id.path_len] != '\0') return false;
  for (uint32_t i = 0; i < id.path_len; ++i) {
    if (id.path[i] == '\0') return false;
  }
  if (id.build_id_len > kMaxBuildId) return false;
  if (id.exec_lo >= id.exec_hi || id.exec_hi > 0xffffffffull) return false;
  return true;
}

bool EntriesWellFormed(const ModuleId& id, const Entry* e, uint32_t n) {
  uint32_t last_seq = 0;
  for (uint32_t i = 0; i < n; ++i) {
    const Entry& x = e[i];
    if ((x.offset & 3u) != 0) return false;
    if (x.offset < id.exec_lo || x.offset >= id.exec_hi) return false;
    if ((x.flags & ~kKnownEntryFlags) != 0) return false;
    if (x.first_seq == kNoSeq) return false;
    if (i > 0 && x.first_seq <= last_seq) return false;
    last_seq = x.first_seq;
    const bool heavy = (x.flags & kEntryHeavy) != 0;
    if (heavy != (x.heavy_seq != kNoSeq)) return false;
    if (heavy && x.heavy_seq < x.first_seq) return false;
  }
  return true;
}

bool ModuleIdentityMatches(const ModuleId& recorded, const ModuleId& now) {
  if (recorded.path_len != now.path_len || memcmp(recorded.path, now.path, now.path_len) != 0) {
    return false;
  }
  if (recorded.file_offset != now.file_offset) return false;
  if (recorded.build_id_len != now.build_id_len ||
      memcmp(recorded.build_id, now.build_id, now.build_id_len) != 0) {
    return false;
  }
  // Without a build-id the file itself has to be the same one.
  if (now.build_id_len == 0 &&
      (recorded.file_size != now.file_size || recorded.mtime_ns != now.mtime_ns)) {
    return false;
  }
  return true;
}

size_t SerializedSize(const Manifest& m) {
  return kHeaderBytes + static_cast<size_t>(m.n_modules) * kModuleBytes +
         static_cast<size_t>(m.n_entries) * kEntryBytes;
}

bool Serialize(const Manifest& m, uint8_t* out, size_t cap, size_t* written) {
  if (m.n_modules > kMaxModules || m.n_entries > kMaxEntries) return false;
  const size_t size = SerializedSize(m);
  if (out == nullptr || cap < size) return false;
  uint32_t next = 0;
  for (uint32_t i = 0; i < m.n_modules; ++i) {
    if (!ModuleWellFormed(m.modules[i])) return false;
    if (m.module_first[i] != next || m.module_count[i] > m.n_entries - next) return false;
    if (m.module_count[i] == 0) return false;
    if (!EntriesWellFormed(m.modules[i], m.entries + next, m.module_count[i])) return false;
    next += m.module_count[i];
  }
  if (next != m.n_entries) return false;

  memset(out, 0, size);
  memcpy(out, kMagic, 8);
  Put32(out + 8, kFormatVersion);
  Put32(out + 12, kHeaderBytes);
  memcpy(out + 16, m.translator_id, 16);
  Put32(out + 32, m.n_modules);
  Put32(out + 36, m.n_entries);
  Put64(out + 40, m.created_ms);
  Put32(out + 56, kModuleBytes);
  Put32(out + 60, kEntryBytes);
  uint8_t* p = out + kHeaderBytes;
  for (uint32_t i = 0; i < m.n_modules; ++i, p += kModuleBytes) {
    const ModuleId& id = m.modules[i];
    Put16(p, static_cast<uint16_t>(id.path_len));
    p[2] = static_cast<uint8_t>(id.build_id_len);
    Put32(p + 4, m.module_count[i]);
    Put64(p + 8, id.file_offset);
    Put64(p + 16, id.file_size);
    Put64(p + 24, static_cast<uint64_t>(id.mtime_ns));
    Put64(p + 32, id.exec_lo);
    Put64(p + 40, id.exec_hi);
    memcpy(p + 48, id.build_id, id.build_id_len);
    memcpy(p + 80, id.path, id.path_len);
  }
  for (uint32_t i = 0; i < m.n_entries; ++i, p += kEntryBytes) {
    Put32(p, m.entries[i].offset);
    Put32(p + 4, m.entries[i].first_seq);
    Put32(p + 8, m.entries[i].heavy_seq);
    Put32(p + 12, m.entries[i].flags);
  }
  Put64(out + kChecksumAt, Checksum(out, size));
  if (written != nullptr) *written = size;
  return true;
}

ParseError Parse(const uint8_t* data, size_t len, const uint8_t translator_id[16], Manifest* out,
                 Entry* entry_buf, uint32_t entry_cap) {
  if (data == nullptr || len < kHeaderBytes) return kParseTooShort;
  if (memcmp(data, kMagic, 8) != 0) return kParseBadMagic;
  if (Get32(data + 8) != kFormatVersion) return kParseBadVersion;
  const uint32_t n_modules = Get32(data + 32);
  const uint32_t n_entries = Get32(data + 36);
  if (Get32(data + 12) != kHeaderBytes || Get32(data + 56) != kModuleBytes ||
      Get32(data + 60) != kEntryBytes || n_modules > kMaxModules || n_entries > kMaxEntries ||
      len != kHeaderBytes + static_cast<size_t>(n_modules) * kModuleBytes +
                 static_cast<size_t>(n_entries) * kEntryBytes) {
    return kParseBadSizes;
  }
  if (Get64(data + kChecksumAt) != Checksum(data, len)) return kParseBadChecksum;
  if (memcmp(data + 16, translator_id, 16) != 0) return kParseWrongTranslator;
  if (n_entries > entry_cap || (n_entries != 0 && entry_buf == nullptr)) return kParseNoRoom;

  memset(out, 0, sizeof(*out));
  memcpy(out->translator_id, data + 16, 16);
  out->created_ms = Get64(data + 40);
  out->n_modules = n_modules;
  const uint8_t* p = data + kHeaderBytes;
  uint32_t next = 0;
  for (uint32_t i = 0; i < n_modules; ++i, p += kModuleBytes) {
    ModuleId& id = out->modules[i];
    id.path_len = Get16(p);
    id.build_id_len = p[2];
    const uint32_t count = Get32(p + 4);
    id.file_offset = Get64(p + 8);
    id.file_size = Get64(p + 16);
    id.mtime_ns = static_cast<int64_t>(Get64(p + 24));
    id.exec_lo = Get64(p + 32);
    id.exec_hi = Get64(p + 40);
    if (id.build_id_len > kMaxBuildId || id.path_len > kMaxPath || p[3] != 0) return kParseBadModule;
    memcpy(id.build_id, p + 48, id.build_id_len);
    memcpy(id.path, p + 80, id.path_len);
    id.path[id.path_len] = '\0';
    // Everything past the used bytes must be zero, as Serialize leaves it.
    for (uint32_t k = id.build_id_len; k < kMaxBuildId; ++k) {
      if (p[48 + k] != 0) return kParseBadModule;
    }
    for (uint32_t k = id.path_len; k < kMaxPath + 1; ++k) {
      if (p[80 + k] != 0) return kParseBadModule;
    }
    if (!ModuleWellFormed(id) || count == 0 || count > n_entries - next) return kParseBadModule;
    out->module_first[i] = next;
    out->module_count[i] = count;
    next += count;
  }
  if (next != n_entries) return kParseBadModule;
  for (uint32_t i = 0; i < n_entries; ++i, p += kEntryBytes) {
    entry_buf[i].offset = Get32(p);
    entry_buf[i].first_seq = Get32(p + 4);
    entry_buf[i].heavy_seq = Get32(p + 8);
    entry_buf[i].flags = Get32(p + 12);
  }
  for (uint32_t i = 0; i < n_modules; ++i) {
    if (!EntriesWellFormed(out->modules[i], entry_buf + out->module_first[i], out->module_count[i])) {
      return kParseBadEntry;
    }
  }
  out->entries = entry_buf;
  out->n_entries = n_entries;
  return kParseOk;
}

}  // namespace modavd_pt
