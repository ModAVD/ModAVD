/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// The control thread's files and memory (pt_io.h) against a fake OS: writing the
// manifest atomically and saying which step failed with which errno, and giving the
// recording's and the replay's buffers back the right way (unmapped when only the
// control thread had them, emptied but left mapped when the hook may still look).
#include <errno.h>
#include <string.h>

#include <map>
#include <set>
#include <string>
#include <vector>

#include "pt_test.h"
#include "pt_io.h"

using namespace modavd_pt;

namespace {

struct FakeOs {
  // The file system.
  std::set<std::string> dirs;
  std::map<std::string, std::vector<uint8_t>> files;
  std::map<int, std::string> open_fds;
  int next_fd = 3;
  // Failures to inject: the step and its errno.
  std::string fail_step;
  int fail_err = 0;
  size_t write_chunk = 0;  // > 0: each write takes at most this many bytes
  std::vector<std::string> calls;

  int Fail(const char* step) { return fail_step == step ? -fail_err : 0; }
  int Mkdir(const char* dir) {
    calls.push_back("mkdir");
    if (const int e = Fail("mkdir")) return e;
    dirs.insert(dir);
    return 0;
  }
  int Open(const char* path) {
    calls.push_back("open");
    if (const int e = Fail("open")) return e;
    files[path].clear();
    open_fds[next_fd] = path;
    return next_fd++;
  }
  long Write(int fd, const void* p, size_t n) {
    calls.push_back("write");
    if (fail_step == "write") return fail_err == 0 ? 0 : -fail_err;
    if (write_chunk != 0 && n > write_chunk) n = write_chunk;
    std::vector<uint8_t>& f = files[open_fds.at(fd)];
    f.insert(f.end(), static_cast<const uint8_t*>(p), static_cast<const uint8_t*>(p) + n);
    return static_cast<long>(n);
  }
  int Fsync(int) {
    calls.push_back("fsync");
    return Fail("fsync");
  }
  int Close(int fd) {
    calls.push_back("close");
    open_fds.erase(fd);
    return 0;
  }
  int Rename(const char* from, const char* to) {
    calls.push_back("rename");
    if (const int e = Fail("rename")) return e;
    files[to] = files[from];
    files.erase(from);
    return 0;
  }
  int Unlink(const char* path) {
    calls.push_back("unlink");
    return files.erase(path) != 0 ? 0 : -ENOENT;
  }

  // Memory.
  struct Region {
    size_t bytes;
    int unmapped = 0, dropped = 0;
  };
  std::map<void*, Region> regions;
  std::vector<std::vector<uint8_t>> backing;
  int fail_map_at = -1;  // the n-th Map (0-based) fails
  int maps = 0;
  void* Map(size_t bytes) {
    if (maps++ == fail_map_at) return nullptr;
    backing.emplace_back(bytes + 1, 0);
    void* p = backing.back().data();
    Region r;
    r.bytes = bytes;
    regions[p] = r;
    return p;
  }
  void Unmap(void* p, size_t bytes) {
    CHECK_EQ(regions.at(p).bytes, bytes);
    ++regions.at(p).unmapped;
  }
  void Drop(void* p, size_t bytes) {
    CHECK_EQ(regions.at(p).bytes, bytes);
    ++regions.at(p).dropped;
  }
};

const char* kDir = "/data/user/0/com.example/code_cache/modavd-pt";
const char* kFile = "/data/user/0/com.example/code_cache/modavd-pt/com.example.ptm";

std::vector<uint8_t> Data(size_t n, uint8_t seed) {
  std::vector<uint8_t> d(n);
  for (size_t i = 0; i < n; ++i) d[i] = static_cast<uint8_t>(seed + i * 7);
  return d;
}

}  // namespace

PT_TEST(a_manifest_is_written_atomically) {
  FakeOs os;
  const std::vector<uint8_t> data = Data(10000, 1);
  os.write_chunk = 4096;  // short writes are carried on
  const WriteResult r = WriteFileAtomically(&os, kDir, kFile, data.data(), data.size(), 1234);
  CHECK(r.ok);
  CHECK(strcmp(r.step, "") == 0);
  CHECK(os.dirs.count(kDir) == 1);
  CHECK(os.files.count(kFile) == 1);
  CHECK(os.files[kFile] == data);
  CHECK_EQ(os.files.size(), 1u);  // no temporary file left
  CHECK(std::string(r.tmp) == std::string(kFile) + ".tmp1234");
  CHECK(os.open_fds.empty());
  // The order: the data is on disk before the name points at it.
  std::vector<std::string> want = {"mkdir", "open", "write", "write", "write", "fsync", "close", "rename"};
  CHECK(os.calls == want);
}

PT_TEST(a_failed_step_is_named_with_its_errno_and_leaves_the_old_file) {
  struct Case {
    const char* step;
    int err;
    bool opened;
  };
  const Case cases[] = {
      {"mkdir", EACCES, false}, {"open", EACCES, false}, {"open", ENOSPC, false},
      {"write", ENOSPC, true},  {"write", 0, true},      {"fsync", EIO, true},
      {"rename", EXDEV, true},
  };
  const std::vector<uint8_t> old = Data(100, 9), fresh = Data(5000, 3);
  for (const Case& c : cases) {
    FakeOs os;
    os.files[kFile] = old;
    os.fail_step = c.step;
    os.fail_err = c.err;
    const WriteResult r = WriteFileAtomically(&os, kDir, kFile, fresh.data(), fresh.size(), 77);
    CHECK(!r.ok);
    CHECK(strcmp(r.step, c.step) == 0);
    CHECK_EQ(r.err, c.err);
    CHECK(os.files[kFile] == old);   // the previous manifest is untouched
    CHECK_EQ(os.files.size(), 1u);   // and the temporary one is gone
    CHECK(os.open_fds.empty());      // nothing left open
    bool unlinked = false;
    for (const std::string& s : os.calls) unlinked = unlinked || s == "unlink";
    CHECK_EQ(unlinked, c.opened);
  }
}

PT_TEST(a_name_that_does_not_fit_touches_nothing) {
  FakeOs os;
  const std::string long_path = std::string(kDir) + "/" + std::string(600, 'a');
  const uint8_t b = 1;
  const WriteResult r = WriteFileAtomically(&os, kDir, long_path.c_str(), &b, 1, 1);
  CHECK(!r.ok);
  CHECK(strcmp(r.step, "name") == 0);
  CHECK(os.calls.empty());
  // No directory to make: straight to the file.
  FakeOs os2;
  CHECK(WriteFileAtomically(&os2, nullptr, kFile, &b, 1, 1).ok);
  CHECK(os2.dirs.empty());
  CHECK(os2.calls.front() == "open");
}

PT_TEST(buffers_go_back_by_who_may_still_read_them) {
  FakeOs os;
  void* control[3];
  void* shared[2];
  {
    Regions<FakeOs> mem(&os);
    control[0] = mem.Map(100, kControlOnly);
    shared[0] = mem.Map(200, kSeenByHook);
    control[1] = mem.Map(300, kControlOnly);
    shared[1] = mem.Map(400, kSeenByHook);
    control[2] = mem.Map(500, kControlOnly);
    for (void* p : control) CHECK(p != nullptr);
    for (void* p : shared) CHECK(p != nullptr);
    // Given back early (the replay's manifest once the plan has it), and again: once.
    mem.Release(control[1]);
    mem.Release(control[1]);
    mem.Release(nullptr);
    CHECK_EQ(os.regions.at(control[1]).unmapped, 1);
    CHECK_EQ(os.regions.at(control[0]).unmapped, 0);
    // A hook-seen one given back early is emptied, still mapped.
    mem.Release(shared[1]);
    CHECK_EQ(os.regions.at(shared[1]).dropped, 1);
  }
  // Out of scope: the rest, each exactly once.
  for (void* p : control) {
    CHECK_EQ(os.regions.at(p).unmapped, 1);
    CHECK_EQ(os.regions.at(p).dropped, 0);
  }
  for (void* p : shared) {
    CHECK_EQ(os.regions.at(p).unmapped, 0);  // never: a hook may still be reading
    CHECK_EQ(os.regions.at(p).dropped, 1);
  }
}

PT_TEST(a_recording_that_cannot_get_all_its_memory_leaks_none) {
  for (int fail_at = 0; fail_at < 5; ++fail_at) {
    FakeOs os;
    os.fail_map_at = fail_at;
    {
      Regions<FakeOs> mem(&os);
      bool all = true;
      for (int i = 0; i < 5; ++i) all = mem.Map(64 * (i + 1), kControlOnly) != nullptr && all;
      CHECK(!all);
    }
    CHECK_EQ(os.regions.size(), 4u);
    for (auto& r : os.regions) CHECK_EQ(r.second.unmapped, 1);
  }
  // More regions than it holds: refused, not lost.
  FakeOs os;
  {
    Regions<FakeOs, 2> mem(&os);
    CHECK(mem.Map(1, kControlOnly) != nullptr);
    CHECK(mem.Map(2, kSeenByHook) != nullptr);
    CHECK(mem.Map(3, kControlOnly) == nullptr);
  }
  CHECK_EQ(os.regions.size(), 2u);
  CHECK_EQ(os.maps, 2);
}

int main() { return pt_test::RunAll("io_test"); }
