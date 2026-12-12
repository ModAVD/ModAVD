/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// What the control thread does with files and memory, with the OS as a template
// parameter so io_test.cc runs it against fakes:
//   - WriteFileAtomically: <path>.tmp<pid>, write, fsync, rename over <path>. On any
//     failure the temporary file is removed and the result names the step and its
//     errno, for the log line.
//   - Regions: the buffers a recording or a replay maps, and how they go back when
//     it ends. One only the control thread touches is unmapped. One the publication
//     hook may still read (the event log, the replay jobs and their hash) stays
//     mapped and is only emptied (MADV_DONTNEED): a hook that saw the "on" flag just
//     before it was cleared can still be inside it, and from then on reads zeros
//     there, which it takes for "nothing here".
#ifndef MODAVD_BRIDGE_PRETRANS_PT_IO_H_
#define MODAVD_BRIDGE_PRETRANS_PT_IO_H_

#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

namespace modavd_pt {

struct WriteResult {
  bool ok;
  const char* step;  // where it failed: "name", "mkdir", "open", "write", "fsync", "rename"
  int err;           // that step's errno (0: a write that made no progress, or "name")
  char tmp[512];     // the temporary file it used
};

// Os, each returning 0 / a count / an fd on success and -errno on failure:
//   int  Mkdir(const char* dir)        0 when the directory is there afterwards
//   int  Open(const char* path)        O_WRONLY | O_CREAT | O_TRUNC, mode 0600
//   long Write(int fd, const void* p, size_t n)   bytes written (retries EINTR itself)
//   int  Fsync(int fd), Close(int fd), Rename(const char* from, const char* to),
//        Unlink(const char* path)
// dir may be nullptr (no mkdir).
template <class Os>
WriteResult WriteFileAtomically(Os* os, const char* dir, const char* path, const uint8_t* data,
                                size_t len, int pid) {
  WriteResult r;
  r.ok = false;
  r.step = "name";
  r.err = 0;
  const int n = snprintf(r.tmp, sizeof(r.tmp), "%s.tmp%d", path, pid);
  if (n <= 0 || static_cast<size_t>(n) >= sizeof(r.tmp)) {
    r.tmp[0] = '\0';
    return r;
  }
  if (dir != nullptr) {
    const int e = os->Mkdir(dir);
    if (e < 0) {
      r.step = "mkdir";
      r.err = -e;
      return r;
    }
  }
  const int fd = os->Open(r.tmp);
  if (fd < 0) {
    r.step = "open";
    r.err = -fd;
    return r;
  }
  size_t at = 0;
  int err = 0;
  const char* step = nullptr;
  while (at < len) {
    const long w = os->Write(fd, data + at, len - at);
    if (w <= 0) {
      step = "write";
      err = w < 0 ? static_cast<int>(-w) : 0;
      break;
    }
    at += static_cast<size_t>(w);
  }
  if (step == nullptr) {
    const int e = os->Fsync(fd);
    if (e < 0) {
      step = "fsync";
      err = -e;
    }
  }
  os->Close(fd);
  if (step == nullptr) {
    const int e = os->Rename(r.tmp, path);
    if (e < 0) {
      step = "rename";
      err = -e;
    }
  }
  if (step != nullptr) {
    os->Unlink(r.tmp);
    r.step = step;
    r.err = err;
    return r;
  }
  r.ok = true;
  r.step = "";
  return r;
}

enum Sharing : uint8_t {
  kControlOnly = 0,  // unmapped when given back
  kSeenByHook = 1,   // emptied (MADV_DONTNEED) when given back, never unmapped
};

// Os: void* Map(size_t bytes)  zeroed, nullptr on failure
//     void Unmap(void* p, size_t bytes)
//     void Drop(void* p, size_t bytes)   MADV_DONTNEED: the pages go, the range stays
// Everything not given back yet goes back when the Regions goes out of scope, so an
// early return (a failed allocation half way) leaks nothing.
template <class Os, int N = 8>
class Regions {
 public:
  explicit Regions(Os* os) : os_(os) {}
  ~Regions() { ReleaseAll(); }
  Regions(const Regions&) = delete;
  Regions& operator=(const Regions&) = delete;

  void* Map(size_t bytes, Sharing sharing) {
    if (n_ >= N) return nullptr;
    void* p = os_->Map(bytes);
    if (p == nullptr) return nullptr;
    r_[n_++] = {p, bytes, sharing, false};
    return p;
  }
  // Gives one region back now; nothing for nullptr or a region already given back.
  void Release(const void* p) {
    for (int i = 0; i < n_; ++i) {
      if (r_[i].p == p && !r_[i].done) Give(&r_[i]);
    }
  }
  void ReleaseAll() {
    for (int i = 0; i < n_; ++i) {
      if (!r_[i].done) Give(&r_[i]);
    }
  }

 private:
  struct R {
    void* p;
    size_t bytes;
    Sharing sharing;
    bool done;
  };
  void Give(R* r) {
    if (r->sharing == kControlOnly) {
      os_->Unmap(r->p, r->bytes);
    } else {
      os_->Drop(r->p, r->bytes);
    }
    r->done = true;
  }
  Os* os_;
  R r_[N] = {};
  int n_ = 0;
};

}  // namespace modavd_pt

#endif  // MODAVD_BRIDGE_PRETRANS_PT_IO_H_
