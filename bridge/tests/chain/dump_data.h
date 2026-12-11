/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Optional real data for the host tests: heavy regions dumped from a running
// process, and the exit list an independent offline tool made for the same process.
// The data is not in the repository (it comes from a private test run); the tests
// that use it skip when it is not there.
//
// MODAVD_CHAIN_DUMP names a directory laid out like this:
//   <dir>/<list>.tsv           header line, then tab-separated
//                              site src src_g pc slot shape H result   (hex; shape adj|sig)
//   <dir>/<tag>/regdump.txt    "R <start hex> <length>" then one line of hex bytes, repeated
//   <dir>/<tag>/procmaps.txt   /proc/<pid>/maps of that process
// MODAVD_CHAIN_DUMP_LIST (default patch2.log.list.tsv) and the tag (pA, pB) pick the files.
#ifndef MODAVD_BRIDGE_TESTS_CHAIN_DUMP_DATA_H_
#define MODAVD_BRIDGE_TESTS_CHAIN_DUMP_DATA_H_

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <map>
#include <string>
#include <unordered_map>
#include <vector>

namespace chain_test {

struct ListedSite {
  uint64_t site = 0;
  uint64_t pc = 0;
  uint64_t slot = 0;
  uint64_t host = 0;  // what the slot held when the list was made
  bool signal_check = false;
  bool accepted = false;  // passed the offline tool's shape and slot rules
  bool heavy_target = false;  // ... and the slot held heavy code for that pc
};

struct DumpRegion {
  uint64_t start = 0;
  uint64_t guest_pc = 0;
  std::vector<uint8_t> bytes;
  std::vector<ListedSite> sites;  // in address order
};

struct Dump {
  bool loaded = false;
  std::string why;
  std::vector<DumpRegion> regions;  // dumped regions the list knows as a source
  size_t dumped_regions = 0;
  size_t listed_sites = 0;
  uint64_t text_begin = 0, text_end = 0;
  std::unordered_map<uint64_t, uint64_t> second_level;  // pc >> 24 -> table base

  static uint64_t Oracle(void* ctx, uint64_t pc) {
    const Dump* d = static_cast<const Dump*>(ctx);
    auto it = d->second_level.find(pc >> 24);
    return it == d->second_level.end() ? 0 : it->second + (pc & 0xffffffu) * 8;
  }

  static const Dump& Get(const char* tag_name) {
    static std::map<std::string, Dump> cache;
    const std::string tag(tag_name);
    auto it = cache.find(tag);
    if (it != cache.end()) return it->second;
    Dump& d = cache[tag];
    d.Load(tag);
    return d;
  }

 private:
  static int HexVal(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
  }

  static bool ReadLine(FILE* f, std::string* out) {
    out->clear();
    char buf[65536];
    while (fgets(buf, sizeof(buf), f) != nullptr) {
      out->append(buf);
      if (!out->empty() && out->back() == '\n') {
        while (!out->empty() && (out->back() == '\n' || out->back() == '\r')) out->pop_back();
        return true;
      }
    }
    return !out->empty();
  }

  void Load(const std::string& tag) {
    const char* dir = getenv("MODAVD_CHAIN_DUMP");
    if (dir == nullptr || dir[0] == '\0') {
      why = "MODAVD_CHAIN_DUMP is not set";
      return;
    }
    const char* list_name = getenv("MODAVD_CHAIN_DUMP_LIST");
    const std::string base(dir);
    const std::string list_path =
        base + "/" + (list_name != nullptr && list_name[0] != '\0' ? list_name : "patch2.log.list.tsv");

    // 1. the dump
    std::unordered_map<uint64_t, std::vector<uint8_t>> dumped;
    {
      FILE* f = fopen((base + "/" + tag + "/regdump.txt").c_str(), "rb");
      if (f == nullptr) {
        why = "no " + tag + "/regdump.txt under MODAVD_CHAIN_DUMP";
        return;
      }
      std::string line;
      while (ReadLine(f, &line)) {
        unsigned long long start = 0, length = 0;
        if (sscanf(line.c_str(), "R %llx %llu", &start, &length) != 2) continue;
        std::string hex;
        if (!ReadLine(f, &hex)) break;
        std::vector<uint8_t> bytes;
        bytes.reserve(length);
        int hi = -1;
        for (char c : hex) {
          const int v = HexVal(c);
          if (v < 0) continue;  // the dump tool leaves blanks between chunks
          if (hi < 0) {
            hi = v;
          } else {
            bytes.push_back(static_cast<uint8_t>(hi * 16 + v));
            hi = -1;
          }
        }
        if (bytes.size() == length) dumped[start] = std::move(bytes);
      }
      fclose(f);
    }
    dumped_regions = dumped.size();

    // 2. the translator's executable segment
    {
      FILE* f = fopen((base + "/" + tag + "/procmaps.txt").c_str(), "rb");
      if (f == nullptr) {
        why = "no " + tag + "/procmaps.txt";
        return;
      }
      std::string line;
      while (ReadLine(f, &line)) {
        unsigned long long s = 0, e = 0;
        char perms[8] = {};
        if (sscanf(line.c_str(), "%llx-%llx %7s", &s, &e, perms) != 3) continue;
        const size_t n = line.size();
        static const char kName[] = "/libndk_translation.so";
        if (n >= sizeof(kName) - 1 && line.compare(n - (sizeof(kName) - 1), sizeof(kName) - 1, kName) == 0 &&
            perms[2] == 'x') {
          text_begin = s;
          text_end = e;
        }
      }
      fclose(f);
      if (text_begin == 0) {
        why = "translator text not found in procmaps.txt";
        return;
      }
    }

    // 3. the offline list
    std::unordered_map<uint64_t, size_t> index;
    {
      FILE* f = fopen(list_path.c_str(), "rb");
      if (f == nullptr) {
        why = "no exit list at " + list_path;
        return;
      }
      std::string line;
      ReadLine(f, &line);  // header
      while (ReadLine(f, &line)) {
        unsigned long long site, src, srcg, pc, slot, host;
        char shape[16] = {}, result[40] = {};
        if (sscanf(line.c_str(), "%llx\t%llx\t%llx\t%llx\t%llx\t%15s\t%llx\t%39s", &site, &src,
                   &srcg, &pc, &slot, shape, &host, result) != 8) {
          continue;
        }
        ++listed_sites;
        ListedSite s;
        s.site = site;
        s.pc = pc;
        s.slot = slot;
        s.host = host;
        s.signal_check = strcmp(shape, "sig") == 0;
        s.accepted = strcmp(result, "l2_mismatch") != 0 && strcmp(result, "slot_unaligned") != 0 &&
                     strcmp(result, "slot_not_child_rw") != 0 && strcmp(result, "pc_range") != 0 &&
                     strcmp(result, "read_fail") != 0;
        s.heavy_target = strcmp(result, "link") == 0 || strcmp(result, "rel32_out") == 0;
        if (s.accepted) {
          // The second-level table base this (pc, slot) pair implies. The offline
          // tool checked each pair against the live first-level table.
          const uint64_t implied = slot - (pc & 0xffffffu) * 8;
          auto ins = second_level.emplace(pc >> 24, implied);
          if (!ins.second && ins.first->second != implied) {
            why = "the list implies two table bases for one pc group";
            fclose(f);
            return;
          }
        }
        auto d = dumped.find(src);
        if (d == dumped.end()) continue;
        auto ix = index.find(src);
        if (ix == index.end()) {
          ix = index.emplace(src, regions.size()).first;
          DumpRegion r;
          r.start = src;
          r.guest_pc = srcg;
          r.bytes = d->second;
          regions.push_back(std::move(r));
        }
        regions[ix->second].sites.push_back(s);
      }
      fclose(f);
    }
    if (regions.empty()) {
      why = "no dumped region appears in the list";
      return;
    }
    loaded = true;
  }
};

}  // namespace chain_test

#endif  // MODAVD_BRIDGE_TESTS_CHAIN_DUMP_DATA_H_
