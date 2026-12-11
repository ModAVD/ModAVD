/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Pretranslator for ndk_translation 0.2.3 (build-id 553ba82b...): the Android side.
// EXPERIMENTAL, off by default; see pt_api.h for the properties and the section on
// pretranslation in bridge/README.md for what it does and how it is gated.
//
// Threads, all in the app process, none in zygote:
//   - the publication hook (any thread that publishes a translation): appends to the
//     recording log, or tells the replay plan what was published; no lock, no
//     allocation, no system call except one futex wake when a module becomes ready;
//   - one control thread, started by the hook at the first publication it sees after
//     the process was enabled (so never during specialization): records (folds the
//     log, scans /proc/self/maps, writes the manifest) or replays (reads the
//     manifest, finds the modules, starts the workers, logs);
//   - replay: K worker threads that call the translator.
// Our hook sits in the translator's SetTranslatedAndUnlock GOT slot, in front of the
// original or of the chainer's stand-in when modavd.chain installed one first, and
// every publication we cause goes through that slot too, so the hook (and the
// chainer) see them like any other.

#include <android/log.h>
#include <dlfcn.h>
#include <elf.h>
#include <errno.h>
#include <fcntl.h>
#include <link.h>
#include <linux/futex.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/system_properties.h>
#include <time.h>
#include <unistd.h>

#include "pt_api.h"
#include "pt_config.h"
#include "pt_format.h"
#include "pt_io.h"
#include "pt_modules.h"
#include "pt_plan.h"
#include "pt_probe.h"
#include "pt_record.h"

#define PT_LOG(...) __android_log_print(ANDROID_LOG_INFO, "modavd_pt", __VA_ARGS__)

namespace {

using namespace modavd_pt;

// ---------------------------------------------------------------------------
// The translator.
// ---------------------------------------------------------------------------
struct HostCodePiece {  // 16 bytes, passed in memory after five integer arguments
  const void* code;
  uint32_t size;
};
static_assert(sizeof(HostCodePiece) == 16, "HostCodePiece is passed by value on the stack");
struct HeavyResult {  // > 16 bytes: returned through a hidden pointer (rdi)
  const void* code;
  uint32_t size;
  uint64_t guest_size;
  uint32_t kind;
};
static_assert(sizeof(HeavyResult) == 32, "HeavyOptimizeRegion(pc) result layout");

using SetTranslatedFn = void (*)(void* tc, uint64_t pc, void* entry, uint32_t guest_size,
                                 uint32_t kind, HostCodePiece code);
using FirstGearFn = void (*)(uint64_t pc);
using HeavyFn = HeavyResult (*)(uint64_t pc);
using LockGearUpFn = void* (*)(void* tc, uint64_t pc);
using GetInstanceFn = void* (*)();
using IsExecutableFn = bool (*)(const void* shadow, uint64_t pc, uint64_t size);

int g_installed = 0;
uintptr_t g_base = 0;
SetTranslatedFn g_next = nullptr;  // what our wrapper forwards to: the original or the chainer's
FirstGearFn g_first_gear = nullptr;
HeavyFn g_heavy = nullptr;
LockGearUpFn g_lock_gear_up = nullptr;
GetInstanceFn g_tc_instance = nullptr;
GetInstanceFn g_shadow_instance = nullptr;
IsExecutableFn g_is_executable = nullptr;
void* g_tc = nullptr;      // set by the control thread before workers start
void* g_shadow = nullptr;
uint64_t g_noexec = 0;     // the translator's kEntryNoExec value

// ---------------------------------------------------------------------------
// Per process.
// ---------------------------------------------------------------------------
int g_active = 0;          // enabled in this process
Mode g_mode = kModeOff;    // as configured (auto resolves in the control thread)
int g_record_on = 0;       // the hook appends to the log
int g_plan_on = 0;         // the hook reports to the plan
int* g_mark = nullptr;     // MADV_WIPEONFORK page: 1 here, 0 in a fork child
int g_started = 0;         // the control thread was started
int g_stopping = 0;
pthread_t g_ctl;
pthread_t g_workers[kMaxWorkers];
int g_n_workers = 0;
int g_ctl_joinable = 0;

struct Config {
  int threads = 1, nice = 5;
  bool light = true, heavy = true, heavy_at_gearup = false;
  int record_sec = 120, flush_sec = 5, scan_sec = 60, replay_sec = 180, stats_sec = 5;
  char modules_value[PROP_VALUE_MAX] = {};  // modavd.pt.modules as set
  const char* modules = kDefaultModules;     // the list in force; nullptr: every module
} g_cfg;

char g_pkg[128];
char g_dir[256];          // <code_cache>/modavd-pt
char g_file[256 + 224];   // the manifest
char g_proc[224];
char g_zygote_cmdline[64];  // /proc/self/cmdline in zygote (install), e.g. "zygote64"

EventLog g_log;
constexpr uint32_t kLogCapacity = 1u << 21;
void* g_log_mem = nullptr;  // the log's storage: emptied, never unmapped (the hook writes it)
size_t g_log_bytes = 0;
Plan g_plan;

// Statistics the plan does not keep.
uint64_t g_worker_cpu_ns[kMaxWorkers];
uint64_t g_ctl_cpu_ns = 0;
uint64_t g_io_ns = 0;      // manifest read + parse, or every write
uint64_t g_scan_ns = 0;    // maps scans
uint64_t g_scans = 0;
int64_t g_enabled_ns = 0;

inline bool Active() { return __atomic_load_n(&g_active, __ATOMIC_ACQUIRE) != 0; }
inline bool OwnProcess() {
  return g_mark != nullptr && __atomic_load_n(g_mark, __ATOMIC_RELAXED) == 1;
}
inline int64_t NowNs() {
  timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return static_cast<int64_t>(ts.tv_sec) * 1000000000 + ts.tv_nsec;
}
inline uint64_t ThreadCpuNs() {
  timespec ts;
  clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts);
  return static_cast<uint64_t>(ts.tv_sec) * 1000000000ull + static_cast<uint64_t>(ts.tv_nsec);
}
inline void Futex(uint32_t* word, int op, uint32_t val, const timespec* ts) {
  syscall(SYS_futex, word, op, val, ts, nullptr, 0);
}
void SleepMs(int ms) {
  timespec ts{ms / 1000, static_cast<long>(ms % 1000) * 1000000};
  while (nanosleep(&ts, &ts) != 0 && errno == EINTR) {
  }
}

bool PropGet(const char* name, char value[PROP_VALUE_MAX]) {
  value[0] = '\0';
  return __system_property_get(name, value) > 0;
}
int PropInt(const char* name, int fallback, int lo, int hi) {
  char v[PROP_VALUE_MAX];
  return IntFromProperty(PropGet(name, v) ? v : nullptr, fallback, lo, hi);
}

// ---------------------------------------------------------------------------
// The publication hook.
// ---------------------------------------------------------------------------
void* ControlMain(void*);

void StartControlOnce() {
  int expected = 0;
  if (!__atomic_compare_exchange_n(&g_started, &expected, 1, false, __ATOMIC_ACQ_REL,
                                   __ATOMIC_ACQUIRE)) {
    return;
  }
  const int saved_errno = errno;
  pthread_attr_t attr;
  pthread_attr_init(&attr);
  pthread_attr_setstacksize(&attr, 256 * 1024);
  if (pthread_create(&g_ctl, &attr, &ControlMain, nullptr) == 0) {
    __atomic_store_n(&g_ctl_joinable, 1, __ATOMIC_RELEASE);
  } else {
    __atomic_store_n(&g_record_on, 0, __ATOMIC_RELEASE);
  }
  pthread_attr_destroy(&attr);
  errno = saved_errno;
}

void WrapSetTranslatedAndUnlock(void* tc, uint64_t pc, void* entry, uint32_t guest_size,
                                uint32_t kind, HostCodePiece code) {
  if (Active() && OwnProcess()) {
    if (__atomic_load_n(&g_record_on, __ATOMIC_ACQUIRE) != 0 &&
        (kind == kKindLight || kind == kKindHeavy)) {
      g_log.Append(pc, kind);
    }
    if (__atomic_load_n(&g_plan_on, __ATOMIC_ACQUIRE) != 0) {
      const uint64_t sp = reinterpret_cast<uint64_t>(__builtin_frame_address(0));
      if (g_plan.ObservePublish(pc, kind, sp)) {
        const int saved_errno = errno;
        Futex(g_plan.gen_word(), FUTEX_WAKE_PRIVATE, INT32_MAX, nullptr);
        errno = saved_errno;
      }
    }
    if (__atomic_load_n(&g_started, __ATOMIC_RELAXED) == 0 &&
        __atomic_load_n(&g_stopping, __ATOMIC_RELAXED) == 0) {
      StartControlOnce();
    }
  }
  g_next(tc, pc, entry, guest_size, kind, code);
}

// ---------------------------------------------------------------------------
// Workers.
// ---------------------------------------------------------------------------
struct RealEnv {
  int64_t NowNs() { return ::NowNs(); }
  void Lock(int* word) {
    int c = 0;
    if (__atomic_compare_exchange_n(word, &c, 1, false, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) return;
    if (c != 2) c = __atomic_exchange_n(word, 2, __ATOMIC_ACQUIRE);
    while (c != 0) {
      syscall(SYS_futex, word, FUTEX_WAIT_PRIVATE, 2, nullptr, nullptr, 0);
      c = __atomic_exchange_n(word, 2, __ATOMIC_ACQUIRE);
    }
  }
  void Unlock(int* word) {
    if (__atomic_exchange_n(word, 0, __ATOMIC_RELEASE) == 2) {
      syscall(SYS_futex, word, FUTEX_WAKE_PRIVATE, 1, nullptr, nullptr, 0);
    }
  }
  void Relax() {
    timespec ts{0, 100000};
    nanosleep(&ts, nullptr);
  }
  void WaitGen(uint32_t* word, uint32_t seen) {
    timespec ts{0, 200000000};
    Futex(word, FUTEX_WAIT_PRIVATE, seen, &ts);
  }
  void SleepPause() { SleepMs(1); }
  void AfterJob(int w) { __atomic_store_n(&g_worker_cpu_ns[w], ThreadCpuNs(), __ATOMIC_RELAXED); }
};

struct RealTr {
  bool IsExecutable(uint64_t pc, uint64_t size) { return g_is_executable(g_shadow, pc, size); }
  void FirstGear(uint64_t pc) { g_first_gear(pc); }
  void* LockGearUp(uint64_t pc) { return g_lock_gear_up(g_tc, pc); }
  // The translator's own gear-up (0x18d370, two-gear mode) from here on, step by
  // step; the publication goes through the GOT slot like the translator's.
  void GearUp(uint64_t pc, void* entry) {
    const SetTranslatedFn set = __atomic_load_n(
        reinterpret_cast<SetTranslatedFn*>(g_base + kGotSetTranslated), __ATOMIC_ACQUIRE);
    if (!g_is_executable(g_shadow, pc, 4)) {
      set(g_tc, pc, entry, 4, kKindNoExec, HostCodePiece{reinterpret_cast<const void*>(g_noexec), 0});
      return;
    }
    const HeavyResult r = g_heavy(pc);
    if (g_is_executable(g_shadow, pc, r.guest_size)) {
      set(g_tc, pc, entry, static_cast<uint32_t>(r.guest_size), r.kind, HostCodePiece{r.code, r.size});
    } else {
      set(g_tc, pc, entry, static_cast<uint32_t>(r.guest_size), kKindNoExec,
          HostCodePiece{reinterpret_cast<const void*>(g_noexec), 0});
    }
  }
};

// Synchronous: raised by the thread itself and delivered to it. Blocking one turns a
// fault (or a seccomp trap, SIGSYS) into a kill the process's handlers (the
// translator's, debuggerd's) never see.
constexpr uint64_t kSyncSignals = (1ull << (SIGSEGV - 1)) | (1ull << (SIGBUS - 1)) |
                                  (1ull << (SIGILL - 1)) | (1ull << (SIGFPE - 1)) |
                                  (1ull << (SIGTRAP - 1)) | (1ull << (SIGABRT - 1)) |
                                  (1ull << (SIGSYS - 1));

// Our threads take no asynchronous standard signal: a process-directed one (guest
// or host) goes to a thread that can handle it. Real-time signals (bionic's
// internal ones, debuggerd's backtrace request) stay open.
void BlockAsyncSignals() {
  const uint64_t block = 0xffffffffull & ~kSyncSignals;
  syscall(SYS_rt_sigprocmask, SIG_BLOCK, &block, nullptr, sizeof(uint64_t));
}

void* WorkerMain(void* arg) {
  const int w = static_cast<int>(reinterpret_cast<intptr_t>(arg));
  BlockAsyncSignals();
  char name[16];
  snprintf(name, sizeof(name), "modavd-pt-%d", w);
  prctl(PR_SET_NAME, name, 0, 0, 0);
  setpriority(PRIO_PROCESS, static_cast<id_t>(syscall(SYS_gettid)), g_cfg.nice);
  pthread_attr_t attr;
  void* stack = nullptr;
  size_t size = 0;
  if (pthread_getattr_np(pthread_self(), &attr) == 0) {
    pthread_attr_getstack(&attr, &stack, &size);
    pthread_attr_destroy(&attr);
  }
  if (stack == nullptr || size == 0) return nullptr;  // cannot be told apart: do nothing
  g_plan.SetWorkerStack(w, reinterpret_cast<uint64_t>(stack), reinterpret_cast<uint64_t>(stack) + size);
  RealEnv env;
  RealTr tr;
  RunWorker(&g_plan, &env, &tr, w);
  env.AfterJob(w);
  return nullptr;
}

// ---------------------------------------------------------------------------
// The control thread.
// ---------------------------------------------------------------------------
bool FileStat(void*, const char* path, uint64_t* size, int64_t* mtime_ns) {
  struct stat st;
  if (stat(path, &st) != 0) return false;
  *size = static_cast<uint64_t>(st.st_size);
  *mtime_ns = static_cast<int64_t>(st.st_mtim.tv_sec) * 1000000000 + st.st_mtim.tv_nsec;
  return true;
}

// A mapped file's headers, read from the file: open + pread cannot fault, while the
// mapping can vanish under us (the guest linker maps and unmaps header pages as it
// loads). One open per header (ScanModules does every read of it through that).
int FileOpen(void*, const char* path) {
  const int fd = open(path, O_RDONLY | O_CLOEXEC);
  return fd >= 0 ? fd : -1;
}
bool FilePread(void*, int fd, uint64_t offset, void* buf, size_t len) {
  size_t at = 0;
  while (at < len) {
    const ssize_t r = pread64(fd, static_cast<char*>(buf) + at, len - at,
                              static_cast<off64_t>(offset + at));
    if (r < 0 && errno == EINTR) continue;
    if (r <= 0) break;
    at += static_cast<size_t>(r);
  }
  return at == len;
}
void FileClose(void*, int fd) { close(fd); }

// The translator's own record of executable guest code (a lock-free bitmap). Guest
// code is mapped without PROT_EXEC on the host, so maps cannot tell.
bool GuestExecutable(void*, uint64_t addr, uint64_t len) {
  return g_is_executable(g_shadow, addr, len);
}

// The whole of a small /proc or data file. Returns bytes read, buffer grown with
// realloc (*buf, *cap).
ssize_t ReadWhole(const char* path, char** buf, size_t* cap) {
  const int fd = open(path, O_RDONLY | O_CLOEXEC);
  if (fd < 0) return -1;
  size_t n = 0;
  for (;;) {
    if (n + 65536 > *cap) {
      const size_t want = *cap == 0 ? (1u << 20) : *cap * 2;
      char* p = static_cast<char*>(realloc(*buf, want));
      if (p == nullptr) {
        close(fd);
        return -1;
      }
      *buf = p;
      *cap = want;
    }
    const ssize_t r = read(fd, *buf + n, *cap - n);
    if (r < 0 && errno == EINTR) continue;
    if (r <= 0) break;
    n += static_cast<size_t>(r);
  }
  close(fd);
  return static_cast<ssize_t>(n);
}

// The control thread's: given back when it ends (ControlMain).
char* g_maps = nullptr;
size_t g_maps_cap = 0;
ModuleTable* g_table = nullptr;
ScanScratch* g_scratch = nullptr;  // maps lines and the header cache, kept across scans

bool ScanNow() {
  const int64_t t0 = NowNs();
  const ssize_t n = ReadWhole("/proc/self/maps", &g_maps, &g_maps_cap);
  if (n <= 0) return false;
  ScanEnv env = {};
  env.open = &FileOpen;
  env.pread = &FilePread;
  env.close = &FileClose;
  env.stat = &FileStat;
  env.exec = &GuestExecutable;
  env.modules = g_cfg.modules;
  ScanModules(g_maps, static_cast<size_t>(n), env, g_scratch, g_table);
  g_scan_ns += static_cast<uint64_t>(NowNs() - t0);
  ++g_scans;
  return true;
}

// What the last scan made of the candidates, for the rec: and scan: lines.
void TableText(char* out, size_t cap) {
  const ModuleTable& t = *g_table;
  snprintf(out, cap,
           "table=%d cand=%d unlisted=%d hdr_reads=%d unread=%d notelf=%d notarm64=%d unmapped=%d "
           "notguest=%d statfail=%d dup=%d over=%d",
           t.n, t.candidates, t.unlisted, t.header_reads, t.unreadable, t.not_elf, t.not_arm64,
           t.unmapped_exec, t.not_guest_exec, t.stat_failed, t.duplicates, t.overflow);
}

// argv[0] as /proc/self/cmdline has it now; "" when it cannot be read.
void ReadCmdline(char* out, size_t cap) {
  out[0] = '\0';
  const int fd = open("/proc/self/cmdline", O_RDONLY | O_CLOEXEC);
  if (fd < 0) return;
  const ssize_t n = read(fd, out, cap - 1);
  close(fd);
  out[n > 0 ? n : 0] = '\0';
}

void* MapZeroed(size_t bytes) {
  void* p = mmap(nullptr, bytes, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE,
                 -1, 0);
  return p == MAP_FAILED ? nullptr : p;
}

uint32_t Pow2AtLeast(uint64_t n) {
  uint32_t p = 1024;
  while (p < n && p < (1u << 31)) p <<= 1;
  return p;
}

const char* Basename(const char* path) {
  const char* s = strrchr(path, '/');
  return s != nullptr ? s + 1 : path;
}

// pt_io.h's OS.
struct RealOs {
  int Mkdir(const char* dir) { return (mkdir(dir, 0700) == 0 || errno == EEXIST) ? 0 : -errno; }
  int Open(const char* path) {
    const int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    return fd >= 0 ? fd : -errno;
  }
  long Write(int fd, const void* p, size_t n) {
    for (;;) {
      const ssize_t w = write(fd, p, n);
      if (w >= 0) return static_cast<long>(w);
      if (errno != EINTR) return -errno;
    }
  }
  int Fsync(int fd) { return fsync(fd) == 0 ? 0 : -errno; }
  int Close(int fd) { return close(fd) == 0 ? 0 : -errno; }
  int Rename(const char* from, const char* to) { return rename(from, to) == 0 ? 0 : -errno; }
  int Unlink(const char* path) { return unlink(path) == 0 ? 0 : -errno; }
  void* Map(size_t bytes) { return MapZeroed(bytes); }
  void Unmap(void* p, size_t bytes) { munmap(p, bytes); }
  void Drop(void* p, size_t bytes) { madvise(p, bytes, MADV_DONTNEED); }
};

// The recording is over or not needed: the log's pages go back. It stays mapped: a
// hook that read g_record_on just before it was cleared may still write one slot.
void DropLog() {
  if (g_log_mem != nullptr) madvise(g_log_mem, g_log_bytes, MADV_DONTNEED);
}

// The write= field of a rec: line for a write that was tried.
void WriteText(char* out, size_t cap, const WriteResult& wr) {
  if (wr.ok) {
    snprintf(out, cap, "ok");
  } else if (strcmp(wr.step, "mkdir") == 0) {
    snprintf(out, cap, "failed:mkdir errno=%d (%s) dir=%s", wr.err, strerror(wr.err), g_dir);
  } else if (wr.err != 0) {
    snprintf(out, cap, "failed:%s errno=%d (%s) file=%s", wr.step, wr.err, strerror(wr.err), g_file);
  } else {
    snprintf(out, cap, "failed:%s file=%s", wr.step, g_file);
  }
}

int64_t UpMs() { return (NowNs() - g_enabled_ns) / 1000000; }

// --- record ---------------------------------------------------------------
void RecordLoop() {
  RealOs os;
  // All of these are the control thread's: unmapped when the recording ends, however
  // it ends (Regions gives them back on every return).
  Regions<RealOs> mem(&os);
  const uint32_t cap = kDefaultMaxRecord;
  auto* rows = static_cast<BookRow*>(mem.Map(sizeof(BookRow) * cap, kControlOnly));
  const uint32_t n_slots = Pow2AtLeast(2ull * cap);
  auto* slots = static_cast<uint32_t*>(mem.Map(sizeof(uint32_t) * n_slots, kControlOnly));
  auto* entries = static_cast<Entry*>(mem.Map(sizeof(Entry) * cap, kControlOnly));
  auto* manifest = static_cast<Manifest*>(mem.Map(sizeof(Manifest), kControlOnly));
  const size_t file_cap = kHeaderBytes + kMaxModules * kModuleBytes + static_cast<size_t>(cap) * kEntryBytes;
  auto* file = static_cast<uint8_t*>(mem.Map(file_cap, kControlOnly));
  Book book;
  if (rows == nullptr || slots == nullptr || entries == nullptr || manifest == nullptr ||
      file == nullptr || !book.Init(rows, cap, slots, n_slots)) {
    PT_LOG("rec: pid=%d no memory for the recording; stopped", getpid());
    __atomic_store_n(&g_record_on, 0, __ATOMIC_RELEASE);
    return;
  }
  uint32_t cursor = 0;
  const int64_t t0 = NowNs();
  int64_t next_flush = t0 + static_cast<int64_t>(g_cfg.flush_sec) * 1000000000;
  uint32_t written_rows = 0, written_heavy = 0;
  int writes = 0, written = 0;
  for (;;) {
    const bool stop = __atomic_load_n(&g_stopping, __ATOMIC_ACQUIRE) != 0;
    const bool last = stop || NowNs() - t0 >= static_cast<int64_t>(g_cfg.record_sec) * 1000000000;
    if (last) __atomic_store_n(&g_record_on, 0, __ATOMIC_RELEASE);
    g_log.Drain(&cursor, [&book](uint64_t pc, uint32_t kind, uint32_t seq) { book.Add(pc, kind, seq); });
    const bool changed = book.size() != written_rows || book.heavy_rows() != written_heavy;
    if ((last || NowNs() >= next_flush) && changed && !stop) {
      next_flush = NowNs() + static_cast<int64_t>(g_cfg.flush_sec) * 1000000000;
      ScanNow();
      BuildStats bs;
      BuildManifest(book, *g_table, kTranslatorBuildId,
                    static_cast<uint64_t>(time(nullptr)) * 1000, manifest, entries, cap, &bs);
      size_t len = 0;
      char why[640];
      const int64_t w0 = NowNs();
      if (manifest->n_entries == 0) {
        // No recorded pc lies in a module we recognise: nothing worth a file (the
        // table= counters say what the candidates were).
        snprintf(why, sizeof(why), "empty");
      } else if (!Serialize(*manifest, file, file_cap, &len)) {
        snprintf(why, sizeof(why), "failed:serialize");
      } else {
        const WriteResult wr = WriteFileAtomically(&os, g_dir, g_file, file, len, static_cast<int>(getpid()));
        WriteText(why, sizeof(why), wr);
        if (wr.ok) ++written;
      }
      g_io_ns += static_cast<uint64_t>(NowNs() - w0);
      ++writes;
      written_rows = book.size();
      written_heavy = book.heavy_rows();
      char table[288];
      TableText(table, sizeof(table));
      PT_LOG("rec: pid=%d up=%lldms events=%u ovf=%u rows=%u heavy=%u kept=%u anon=%u "
             "mods=%u/%d skipmods=%u bytes=%zu write=%s writes=%d/%d io_ms=%llu scan_ms=%llu "
             "scans=%llu badpc=%llu full=%llu %s",
             getpid(), static_cast<long long>(UpMs()), cursor, g_log.overflow(), book.size(),
             book.heavy_rows(), bs.kept, bs.anonymous, bs.modules, g_table->n, bs.too_many_modules,
             len, why, written, writes, (unsigned long long)(g_io_ns / 1000000),
             (unsigned long long)(g_scan_ns / 1000000), (unsigned long long)g_scans,
             (unsigned long long)book.bad_pc(), (unsigned long long)book.full(), table);
    }
    if (last) break;
    SleepMs(200);
  }
  g_ctl_cpu_ns = ThreadCpuNs();
  PT_LOG("end: pid=%d mode=record up=%lldms rows=%u heavy=%u writes=%d/%d ctl_cpu_ms=%llu",
         getpid(), static_cast<long long>(UpMs()), book.size(), book.heavy_rows(), written, writes,
         (unsigned long long)(g_ctl_cpu_ns / 1000000));
}

// --- replay ---------------------------------------------------------------
void LogStats(const char* tag) {
  const PlanCounters& c = g_plan.counters();
  uint64_t cpu = 0;
  for (int w = 0; w < g_n_workers; ++w) cpu += __atomic_load_n(&g_worker_cpu_ns[w], __ATOMIC_RELAXED);
  auto P = [](const uint64_t& f) { return (unsigned long long)__atomic_load_n(&f, __ATOMIC_RELAXED); };
  PT_LOG("%s pid=%d up=%lldms jobs=%llu/%llu done=%llu/%llu game=%llu/%llu glh=%llu "
         "already=%llu/%llu notexec=%llu fail=%llu gone=%llu mods=%llu/%llu/%llu/%llu unlisted=%llu "
         "dup=%llu pause=%llu/%llu threads=%d cpu_ms=%llu ctl_cpu_ms=%llu io_ms=%llu scan_ms=%llu scans=%llu",
         tag, getpid(), static_cast<long long>(UpMs()), P(c.jobs_light), P(c.jobs_heavy),
         P(c.done_light), P(c.done_heavy), P(c.game_light), P(c.game_heavy), P(c.game_light_of_heavy),
         P(c.already_light), P(c.already_heavy), P(c.notexec), P(c.fail), P(c.skipped_gone),
         P(c.modules_mapped), P(c.modules_ready), P(c.modules_gone), P(c.modules_mismatch),
         P(c.modules_unlisted), P(c.dup_pc), P(c.pauses), P(c.pause_timeouts), g_n_workers,
         (unsigned long long)(cpu / 1000000), (unsigned long long)(ThreadCpuNs() / 1000000),
         (unsigned long long)(g_io_ns / 1000000), (unsigned long long)(g_scan_ns / 1000000),
         (unsigned long long)g_scans);
}

// 0: replay ran; 1: no usable manifest (auto: record instead).
int ReplayLoop(bool auto_mode) {
  RealOs os;
  // The manifest and its entries are the control thread's (unmapped as soon as the
  // plan has what it needs); the jobs and their hash are read by the hook while
  // g_plan_on is set and a moment after, so they are only emptied when this returns.
  Regions<RealOs> mem(&os);
  char* data = nullptr;
  size_t cap = 0;
  const int64_t r0 = NowNs();
  const ssize_t n = ReadWhole(g_file, &data, &cap);
  if (n <= 0) {
    PT_LOG("load: pid=%d file=%s missing%s", getpid(), g_file, auto_mode ? "; recording instead" : "");
    free(data);
    return 1;
  }
  auto* manifest = static_cast<Manifest*>(mem.Map(sizeof(Manifest), kControlOnly));
  auto* entries = static_cast<Entry*>(mem.Map(sizeof(Entry) * kMaxEntries, kControlOnly));
  ParseError e = manifest != nullptr && entries != nullptr
                     ? Parse(reinterpret_cast<const uint8_t*>(data), static_cast<size_t>(n),
                             kTranslatorBuildId, manifest, entries, kMaxEntries)
                     : kParseNoRoom;
  free(data);
  g_io_ns += static_cast<uint64_t>(NowNs() - r0);
  if (e != kParseOk) {
    PT_LOG("load: pid=%d file=%s bytes=%zd parse=%s%s", getpid(), g_file, n, ParseErrorText(e),
           auto_mode ? "; removed, recording instead" : "; not replaying");
    if (auto_mode) unlink(g_file);
    return 1;
  }
  Plan::Options opt;
  opt.light = g_cfg.light;
  opt.heavy = g_cfg.heavy;
  opt.heavy_at_gearup = g_cfg.heavy_at_gearup;
  opt.modules = g_cfg.modules;
  const uint32_t n_slots = Pow2AtLeast(2ull * manifest->n_entries);
  auto* jobs = static_cast<Job*>(mem.Map(sizeof(Job) * (manifest->n_entries + 1), kSeenByHook));
  auto* hkeys = static_cast<uint64_t*>(mem.Map(sizeof(uint64_t) * n_slots, kSeenByHook));
  auto* hvals = static_cast<uint32_t*>(mem.Map(sizeof(uint32_t) * n_slots, kSeenByHook));
  if (jobs == nullptr || hkeys == nullptr || hvals == nullptr ||
      !g_plan.Build(*manifest, opt, jobs, manifest->n_entries + 1, hkeys, hvals, n_slots)) {
    PT_LOG("load: pid=%d no memory for the plan; not replaying", getpid());
    return 0;
  }
  const uint32_t n_entries = manifest->n_entries, n_modules = manifest->n_modules;
  // The plan copied what it needs from the manifest.
  mem.Release(manifest);
  mem.Release(entries);
  PT_LOG("load: pid=%d file=%s bytes=%zd parse=ok entries=%u mods=%u jobs=%llu/%llu unlisted=%llu "
         "io_ms=%llu",
         getpid(), Basename(g_file), n, n_entries, n_modules,
         (unsigned long long)g_plan.counters().jobs_light,
         (unsigned long long)g_plan.counters().jobs_heavy,
         (unsigned long long)g_plan.counters().modules_unlisted, (unsigned long long)(g_io_ns / 1000000));
  for (int i = 0; i < g_plan.n_modules(); ++i) {
    if (g_plan.module(i).unlisted != 0) {
      PT_LOG("mod: pid=%d i=%d unlisted path=%s (not on modavd.pt.modules)", getpid(), i,
             Basename(g_plan.module(i).id.path));
    }
  }
  // The hook may look at the plan from here on; auto mode stops recording and its
  // log is not needed any more.
  __atomic_store_n(&g_record_on, 0, __ATOMIC_RELEASE);
  DropLog();
  __atomic_store_n(&g_plan_on, 1, __ATOMIC_RELEASE);

  int started = 0;
  for (int w = 0; w < g_cfg.threads; ++w) {
    pthread_attr_t attr;
    pthread_attr_init(&attr);
    pthread_attr_setstacksize(&attr, 1024 * 1024);  // the translator recurses
    if (pthread_create(&g_workers[w], &attr, &WorkerMain, reinterpret_cast<void*>(static_cast<intptr_t>(w))) == 0) {
      ++started;
    }
    pthread_attr_destroy(&attr);
    if (started != w + 1) break;
  }
  g_n_workers = started;

  const int64_t t0 = NowNs();
  const int64_t scan_end = t0 + static_cast<int64_t>(g_cfg.scan_sec) * 1000000000;
  const int64_t replay_end = t0 + static_cast<int64_t>(g_cfg.replay_sec) * 1000000000;
  int64_t next_stats = t0 + static_cast<int64_t>(g_cfg.stats_sec) * 1000000000;
  bool scanning = true;
  bool any_matched = false;
  for (;;) {
    const int64_t now = NowNs();
    if (__atomic_load_n(&g_stopping, __ATOMIC_ACQUIRE) != 0) break;
    if (scanning) {
      bool waiting = false;
      if (ScanNow()) {
        for (int i = 0; i < g_plan.n_modules(); ++i) {
          if (g_plan.module_state(i) != kModWaiting) continue;
          const PlanModule& pm = g_plan.module(i);
          const Module* m = g_table->FindIdentity(pm.id);
          if (m != nullptr) {
            const bool ok = g_plan.MapModule(i, *m);
            any_matched = any_matched || ok;
            PT_LOG("mod: pid=%d i=%d %s path=%s jobs=%u bias=%p", getpid(), i,
                   ok ? "mapped" : "extent-mismatch", Basename(pm.id.path), pm.count,
                   reinterpret_cast<void*>(m->load_bias));
            continue;
          }
          // The same path with another identity: the game was updated.
          bool same_path = false;
          for (int k = 0; k < g_table->n; ++k) {
            const ModuleId& id = g_table->m[k].id;
            if (id.path_len == pm.id.path_len && memcmp(id.path, pm.id.path, id.path_len) == 0 &&
                id.file_offset == pm.id.file_offset) {
              same_path = true;
            }
          }
          if (same_path) {
            g_plan.GiveUp(i, true);
            PT_LOG("mod: pid=%d i=%d identity-mismatch path=%s jobs=%u", getpid(), i,
                   Basename(pm.id.path), pm.count);
          } else {
            waiting = true;
          }
        }
      }
      if (!waiting || now >= scan_end) {
        for (int i = 0; i < g_plan.n_modules(); ++i) {
          if (g_plan.module_state(i) == kModWaiting) {
            PT_LOG("mod: pid=%d i=%d missing path=%s jobs=%u", getpid(), i,
                   Basename(g_plan.module(i).id.path), g_plan.module(i).count);
            g_plan.GiveUp(i, false);
          }
        }
        g_plan.CloseScan();
        Futex(g_plan.gen_word(), FUTEX_WAKE_PRIVATE, INT32_MAX, nullptr);
        scanning = false;
        char table[288];
        TableText(table, sizeof(table));
        PT_LOG("scan: pid=%d up=%lldms scans=%llu scan_ms=%llu %s", getpid(),
               static_cast<long long>(UpMs()), (unsigned long long)g_scans,
               (unsigned long long)(g_scan_ns / 1000000), table);
      }
    }
    if (!scanning && g_plan.Finished()) break;
    if (now >= replay_end) break;
    if (g_cfg.stats_sec > 0 && now >= next_stats) {
      next_stats = now + static_cast<int64_t>(g_cfg.stats_sec) * 1000000000;
      LogStats("st");
    }
    // Look often while the game is loading its libraries, then calm down.
    SleepMs(scanning ? (now - t0 < 10000000000ll ? 100 : 500) : 200);
  }
  g_plan.Stop();
  Futex(g_plan.gen_word(), FUTEX_WAKE_PRIVATE, INT32_MAX, nullptr);
  for (int w = 0; w < g_n_workers; ++w) pthread_join(g_workers[w], nullptr);
  __atomic_store_n(&g_plan_on, 0, __ATOMIC_RELEASE);
  LogStats("end:");
  // auto: a manifest none of whose modules is here any more is stale; record next time.
  if (auto_mode && !any_matched && __atomic_load_n(&g_stopping, __ATOMIC_ACQUIRE) == 0) {
    unlink(g_file);
    PT_LOG("load: pid=%d no recorded module matched; %s removed, the next start records", getpid(),
           Basename(g_file));
  }
  return 0;  // mem empties the jobs and their hash (they stay mapped)
}

void RunControl() {
  // The process name ART gives this process arrives only after the first
  // translations: until then /proc/self/cmdline still says what zygote's said
  // ("zygote64"). Wait for it (two reads in a row must agree: ProcessNamer); the
  // package initialize() was given is the base.
  char cmdline[256] = {};
  const char* name_from = "cmdline";
  bool named = false;
  ProcessNamer namer;
  for (int i = 0; i < 200 && !named; ++i) {
    ReadCmdline(cmdline, sizeof(cmdline));
    named = namer.Feed(g_pkg, cmdline, g_zygote_cmdline);
    if (__atomic_load_n(&g_stopping, __ATOMIC_ACQUIRE) != 0) return;
    if (!named) SleepMs(50);
  }
  if (named) {
    snprintf(g_proc, sizeof(g_proc), "%s", namer.name());
  } else {
    // Not renamed after 10 s: the package's own file, i.e. the main process's.
    snprintf(g_proc, sizeof(g_proc), "%s", g_pkg);
    name_from = "package";
  }
  char manifest_name[224];
  if (!ManifestName(g_proc, manifest_name, sizeof(manifest_name))) {
    PT_LOG("start: pid=%d process name '%s' makes no file name; stopped", getpid(), g_proc);
    return;
  }
  snprintf(g_file, sizeof(g_file), "%s/%s", g_dir, manifest_name);
  g_tc = g_tc_instance();
  g_shadow = g_shadow_instance();
  g_table = static_cast<ModuleTable*>(MapZeroed(sizeof(ModuleTable)));
  g_scratch = static_cast<ScanScratch*>(MapZeroed(sizeof(ScanScratch)));
  const int tmode = *reinterpret_cast<const int*>(g_base + kOffModeVar);
  PT_LOG("start: pid=%d proc=%s name_from=%s cmdline=%s mode=%s file=%s translation_mode=%d", getpid(),
         g_proc, name_from, cmdline, ModeName(g_mode), g_file, tmode);
  if (g_table == nullptr || g_scratch == nullptr) {
    PT_LOG("start: pid=%d no memory for the module table; stopped", getpid());
    return;
  }
  Mode mode = g_mode;
  if (mode == kModeReplay || mode == kModeAuto) {
    if (tmode != kModeTwoGear) {
      PT_LOG("start: pid=%d translation mode %d is not two-gear; not replaying", getpid(), tmode);
      if (mode == kModeReplay) return;
    } else if (ReplayLoop(mode == kModeAuto) == 0) {
      return;
    } else if (mode == kModeReplay) {
      return;
    }
    mode = kModeRecord;
  }
  if (mode == kModeRecord) {
    // auto mode turned to recording late: the log has been filling all along.
    RecordLoop();
  }
}

void* ControlMain(void*) {
  BlockAsyncSignals();
  prctl(PR_SET_NAME, "modavd-pt", 0, 0, 0);
  setpriority(PRIO_PROCESS, static_cast<id_t>(syscall(SYS_gettid)), g_cfg.nice);
  RunControl();
  // However it ended: nothing records any more, and what was the control thread's
  // goes back. The log stays mapped (a hook may still be in it); its pages go.
  __atomic_store_n(&g_record_on, 0, __ATOMIC_RELEASE);
  DropLog();
  free(g_maps);
  g_maps = nullptr;
  g_maps_cap = 0;
  if (g_table != nullptr) munmap(g_table, sizeof(ModuleTable));
  if (g_scratch != nullptr) munmap(g_scratch, sizeof(ScanScratch));
  g_table = nullptr;
  g_scratch = nullptr;
  return nullptr;
}

// ---------------------------------------------------------------------------
// fork.
// ---------------------------------------------------------------------------
// Host fork(): how long and when the forking thread waits for the workers, and why
// that cannot deadlock, is ForkGate's comment (pt_plan.h). Our atfork handlers are
// registered after the chainer's (install order), so this prepare runs before its.
ForkGate g_gate;

int Tid() { return static_cast<int>(syscall(SYS_gettid)); }

bool ForkWatched() {
  return Active() && OwnProcess() && __atomic_load_n(&g_plan_on, __ATOMIC_ACQUIRE) != 0;
}

// Before fork(), in the parent: say so when a worker could not be waited out.
void LogForkWait(const char* who, ForkWait r, int64_t t0) {
  if (r != kForkTimedOut && r != kForkNoSlot) return;
  const int saved_errno = errno;
  if (r == kForkNoSlot) {
    PT_LOG("fork: pid=%d tid=%d %s: more than %d forks at once; this one does not pause the workers",
           getpid(), Tid(), who, kMaxForkers);
  } else {
    int w = -1;
    const int64_t j = g_plan.BusyJob(&w);
    const bool known = j >= 0 && static_cast<uint64_t>(j) < g_plan.n_jobs();
    PT_LOG("fork: pid=%d tid=%d %s: worker %d still inside the translator after %lld ms (pc=%p %s); "
           "forking anyway. The child runs without the pretranslator; if it runs translated code it "
           "may hang there",
           getpid(), Tid(), who, w, static_cast<long long>((NowNs() - t0) / 1000000),
           known ? reinterpret_cast<void*>(g_plan.job(static_cast<uint32_t>(j)).pc) : nullptr,
           known ? (g_plan.job(static_cast<uint32_t>(j)).kind == kJobHeavy ? "heavy" : "light") : "?");
  }
  errno = saved_errno;
}

void AtforkPrepare() {
  if (!ForkWatched()) return;
  const int saved_errno = errno;
  RealEnv env;
  const int64_t t0 = NowNs();
  // Nothing to do when the companion's guard already paused (and waited) for this fork.
  LogForkWait("atfork", g_gate.AtforkPrepare(&g_plan, &env, Tid()), t0);
  errno = saved_errno;
}
void AtforkParent() {
  // Not gated on g_plan_on: a pause begun before the replay ended is still ended here.
  if (g_gate.AtforkParent(&g_plan, Tid())) {
    const int saved_errno = errno;
    Futex(g_plan.gen_word(), FUTEX_WAKE_PRIVATE, INT32_MAX, nullptr);
    errno = saved_errno;
  }
}
void AtforkChild() {
  // Off in the child, whatever happened at the fork: our threads are gone (and the
  // wiped mark page already keeps the hook quiet). No logging here: the child has one
  // thread and a log lock another thread held stays held.
  __atomic_store_n(&g_plan_on, 0, __ATOMIC_RELEASE);
  __atomic_store_n(&g_record_on, 0, __ATOMIC_RELEASE);
  __atomic_store_n(&g_active, 0, __ATOMIC_RELEASE);
}

// ---------------------------------------------------------------------------
// Installation (zygote).
// ---------------------------------------------------------------------------
struct Translator {
  uintptr_t base = 0;
  bool build_id_ok = false;
  struct Seg {
    uintptr_t begin, end;
  } segs[8] = {};
  int n_segs = 0;
};

int FindTranslator(struct dl_phdr_info* info, size_t, void* opaque) {
  if (info->dlpi_name == nullptr || strstr(info->dlpi_name, "libndk_translation.so") == nullptr) {
    return 0;
  }
  auto* out = static_cast<Translator*>(opaque);
  out->base = static_cast<uintptr_t>(info->dlpi_addr);
  for (int i = 0; i < info->dlpi_phnum; ++i) {
    const ElfW(Phdr)& ph = info->dlpi_phdr[i];
    if (ph.p_type == PT_LOAD && (ph.p_flags & PF_R) != 0 && out->n_segs < 8) {
      out->segs[out->n_segs++] = {ph.p_vaddr, ph.p_vaddr + ph.p_filesz};
    }
    if (ph.p_type != PT_NOTE) continue;
    const unsigned char* p = reinterpret_cast<const unsigned char*>(out->base + ph.p_vaddr);
    const unsigned char* end = p + ph.p_memsz;
    while (p + sizeof(ElfW(Nhdr)) <= end) {
      const auto* nh = reinterpret_cast<const ElfW(Nhdr)*>(p);
      const unsigned char* name = p + sizeof(ElfW(Nhdr));
      const unsigned char* desc = name + ((nh->n_namesz + 3u) & ~3u);
      if (nh->n_type == NT_GNU_BUILD_ID && nh->n_namesz == 4 && memcmp(name, "GNU", 4) == 0) {
        out->build_id_ok = nh->n_descsz == sizeof(kTranslatorBuildId) &&
                           memcmp(desc, kTranslatorBuildId, sizeof(kTranslatorBuildId)) == 0;
      }
      p = desc + ((nh->n_descsz + 3u) & ~3u);
    }
  }
  return 1;
}

bool WriteGotSlot(uintptr_t slot, void* value) {
  const long ps = sysconf(_SC_PAGESIZE);
  const uintptr_t page_size = ps > 0 ? static_cast<uintptr_t>(ps) : 0x1000;
  const uintptr_t page = slot & ~(page_size - 1);
  if (((slot + sizeof(void*) - 1) & ~(page_size - 1)) != page) return false;
  if (mprotect(reinterpret_cast<void*>(page), page_size, PROT_READ | PROT_WRITE) != 0) return false;
  __atomic_store_n(reinterpret_cast<void**>(slot), value, __ATOMIC_RELEASE);
  mprotect(reinterpret_cast<void*>(page), page_size, PROT_READ);
  return true;
}

// Is p inside this library (the companion, which the chainer is linked into too)?
bool InThisLibrary(const void* p) {
  Dl_info a = {}, b = {};
  return dladdr(p, &a) != 0 &&
         dladdr(reinterpret_cast<const void*>(&WrapSetTranslatedAndUnlock), &b) != 0 &&
         a.dli_fbase != nullptr && a.dli_fbase == b.dli_fbase;
}

}  // namespace

extern "C" __attribute__((visibility("hidden"))) int modavd_pt_install(void) {
  if (g_installed != 0) return 1;
  char v[PROP_VALUE_MAX];
  bool bad = false;
  const Mode mode = ModeFromProperty(PropGet("modavd.pt", v) ? v : nullptr, &bad);
  if (bad) PT_LOG("install: modavd.pt='%s' is not off|record|replay|auto; not installed", v);
  if (mode == kModeOff) return 0;
  Translator tr;
  if (dl_iterate_phdr(&FindTranslator, &tr) == 0 || tr.base == 0) {
    PT_LOG("install: translator not mapped; not installed");
    return 0;
  }
  if (!tr.build_id_ok) {
    PT_LOG("install: translator build-id is not the one the offsets were taken from; not installed");
    return 0;
  }
  uint32_t failed_vaddr = 0;
  const char* failed = CheckPtLayout(
      [&tr](uint32_t vaddr, uint32_t len) -> const uint8_t* {
        for (int i = 0; i < tr.n_segs; ++i) {
          if (vaddr >= tr.segs[i].begin && vaddr + len <= tr.segs[i].end) {
            return reinterpret_cast<const uint8_t*>(tr.base + vaddr);
          }
        }
        return nullptr;
      },
      &failed_vaddr);
  if (failed != nullptr) {
    PT_LOG("install: translator code at +0x%x is not what the pretranslator assumes (%s); not installed",
           failed_vaddr, failed);
    return 0;
  }
  const uint64_t noexec_var = *reinterpret_cast<const uint64_t*>(tr.base + kGotNoExecVar);
  const uint64_t noexec = noexec_var != 0 ? *reinterpret_cast<const uint64_t*>(noexec_var) : 0;
  if (noexec != tr.base + kOffNoExecStub) {
    PT_LOG("install: kEntryNoExec is %p, expected base+0x%lx; not installed",
           reinterpret_cast<void*>(noexec), static_cast<unsigned long>(kOffNoExecStub));
    return 0;
  }
  void* now = __atomic_load_n(reinterpret_cast<void**>(tr.base + kGotSetTranslated), __ATOMIC_ACQUIRE);
  // The original, or the chainer's stand-in (installed just before us, from the same
  // library): we wrap whichever it is, and every publication reaches both. Anything
  // else is someone we do not know about.
  const GotSlot slot = ClassifyGotSlot(reinterpret_cast<uintptr_t>(now), tr.base + kOffSetTranslated,
                                       reinterpret_cast<uintptr_t>(&WrapSetTranslatedAndUnlock),
                                       InThisLibrary(now));
  if (slot != kSlotOriginal && slot != kSlotOurLibrary) {
    PT_LOG("install: GOT slot of SetTranslatedAndUnlock holds %p, %s; not installed", now,
           slot == kSlotOurs ? "our own wrapper already" : "neither the original nor this library's");
    return 0;
  }
  // Before the slot is ours: without our fork handlers a host fork could not wait for
  // the workers, so no handlers, no pretranslator. (Registered after the chainer's,
  // so our prepare runs before its: see ForkGate.)
  const int atfork_rc = pthread_atfork(&AtforkPrepare, &AtforkParent, &AtforkChild);
  if (atfork_rc != 0) {
    PT_LOG("install: pthread_atfork failed (%d); not installed", atfork_rc);
    return 0;
  }
  g_base = tr.base;
  g_noexec = noexec;
  g_next = reinterpret_cast<SetTranslatedFn>(now);
  g_first_gear = reinterpret_cast<FirstGearFn>(tr.base + kOffFirstGear);
  g_heavy = reinterpret_cast<HeavyFn>(tr.base + kOffHeavyOptimize);
  g_lock_gear_up = reinterpret_cast<LockGearUpFn>(tr.base + kOffLockGearUp);
  g_tc_instance = reinterpret_cast<GetInstanceFn>(tr.base + kOffTcGetInstance);
  g_shadow_instance = reinterpret_cast<GetInstanceFn>(tr.base + kOffShadowGetInstance);
  g_is_executable = reinterpret_cast<IsExecutableFn>(tr.base + kOffIsExecutable);
  if (!WriteGotSlot(tr.base + kGotSetTranslated, reinterpret_cast<void*>(&WrapSetTranslatedAndUnlock))) {
    // The handlers stay registered; they do nothing in a process that is never enabled.
    PT_LOG("install: could not write the translator GOT (errno=%d); not installed", errno);
    return 0;
  }
  // What an app process's cmdline says until ART renames it (inherited from here).
  ReadCmdline(g_zygote_cmdline, sizeof(g_zygote_cmdline));
  __atomic_store_n(&g_installed, 1, __ATOMIC_RELEASE);
  PT_LOG("install: ok pid=%d base=%p next=%s probes=%d zygote=%s (inactive until a process is "
         "enabled)",
         static_cast<int>(getpid()), reinterpret_cast<void*>(tr.base),
         slot == kSlotOriginal ? "original" : "chainer",
         static_cast<int>(sizeof(kPtProbes) / sizeof(kPtProbes[0])), g_zygote_cmdline);
  return 1;
}

extern "C" __attribute__((visibility("default"))) int modavd_pt_on_initialize(const char* package,
                                                                             const char* private_dir) {
  if (package == nullptr) return 0;
  char v[PROP_VALUE_MAX];
  char targets[PROP_VALUE_MAX];
  bool bad = false;
  const Mode mode = ModeFromProperty(PropGet("modavd.pt", v) ? v : nullptr, &bad);
  const bool listed = PropGet("modavd.pt.target", targets) && OnList(targets, package);
  if (__atomic_load_n(&g_installed, __ATOMIC_ACQUIRE) == 0) {
    if (mode != kModeOff && listed) {
      PT_LOG("enable: pkg=%s is a target but the pretranslator is not installed in this zygote "
             "(see its install: line, or restart zygote after setting modavd.pt); not enabled", package);
    }
    return 0;
  }
  if (Active()) return 1;  // inherited (app-zygote child) or a second initialize()
  if (mode == kModeOff || !listed) return 0;
  const char kCodeCache[] = "/code_cache";
  const size_t n = private_dir != nullptr ? strlen(private_dir) : 0;
  if (n < sizeof(kCodeCache) - 1 || n + 16 >= sizeof(g_dir) ||
      strcmp(private_dir + n - (sizeof(kCodeCache) - 1), kCodeCache) != 0) {
    PT_LOG("enable: pkg=%s private dir '%s' is not <data>/code_cache; not enabled", package,
           private_dir != nullptr ? private_dir : "(null)");
    return 0;
  }
  snprintf(g_dir, sizeof(g_dir), "%s/modavd-pt", private_dir);
  snprintf(g_pkg, sizeof(g_pkg), "%s", package);

  const int cpus = static_cast<int>(sysconf(_SC_NPROCESSORS_ONLN));
  g_cfg.threads = PropInt("modavd.pt.threads", DefaultThreads(cpus), 1, kMaxThreads);
  g_cfg.nice = PropInt("modavd.pt.nice", 5, 0, 19);
  g_cfg.light = IsNotZero(PropGet("modavd.pt.light", v) ? v : nullptr);
  g_cfg.heavy = IsNotZero(PropGet("modavd.pt.heavy", v) ? v : nullptr);
  g_cfg.heavy_at_gearup = PropGet("modavd.pt.heavy_at", v) && strcmp(v, "gearup") == 0;
  g_cfg.record_sec = PropInt("modavd.pt.record_sec", 120, 10, 3600);
  g_cfg.flush_sec = PropInt("modavd.pt.flush_sec", 5, 1, 600);
  g_cfg.scan_sec = PropInt("modavd.pt.scan_sec", 60, 1, 600);
  g_cfg.replay_sec = PropInt("modavd.pt.replay_sec", 180, 10, 3600);
  g_cfg.stats_sec = PropInt("modavd.pt.stats_sec", 5, 0, 3600);
  PropGet("modavd.pt.modules", g_cfg.modules_value);
  g_cfg.modules = ModulesFromProperty(g_cfg.modules_value);

  // The fork mark: 1 in this process, 0 in any fork child (whose threads are gone).
  void* mark_page = mmap(nullptr, 0x1000, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  if (mark_page == MAP_FAILED || madvise(mark_page, 0x1000, MADV_WIPEONFORK) != 0) {
    PT_LOG("enable: pkg=%s no MADV_WIPEONFORK (errno=%d); not enabled", package, errno);
    if (mark_page != MAP_FAILED) munmap(mark_page, 0x1000);
    return 0;
  }
  *static_cast<int*>(mark_page) = 1;
  g_mark = static_cast<int*>(mark_page);
  if (mode == kModeRecord || mode == kModeAuto) {
    void* log = MapZeroed(sizeof(Event) * kLogCapacity);
    if (log == nullptr) {
      PT_LOG("enable: pkg=%s no memory for the event log; not enabled", package);
      return 0;
    }
    g_log.Init(static_cast<Event*>(log), kLogCapacity);
    g_log_mem = log;
    g_log_bytes = sizeof(Event) * kLogCapacity;
    // auto records from the start too: if the manifest turns out to be unusable the
    // recording has the whole start-up.
    __atomic_store_n(&g_record_on, 1, __ATOMIC_RELEASE);
  }
  g_mode = mode;
  g_enabled_ns = NowNs();
  __atomic_store_n(&g_active, 1, __ATOMIC_RELEASE);
  PT_LOG("enable: pid=%d pkg=%s mode=%s threads=%d nice=%d light=%d heavy=%d heavy_at=%s "
         "record_sec=%d flush_sec=%d scan_sec=%d replay_sec=%d stats_sec=%d modules=%s cpus=%d dir=%s",
         static_cast<int>(getpid()), package, ModeName(mode), g_cfg.threads, g_cfg.nice,
         g_cfg.light ? 1 : 0, g_cfg.heavy ? 1 : 0, g_cfg.heavy_at_gearup ? "gearup" : "first",
         g_cfg.record_sec, g_cfg.flush_sec, g_cfg.scan_sec, g_cfg.replay_sec, g_cfg.stats_sec,
         g_cfg.modules != nullptr ? g_cfg.modules : "*", cpus, g_dir);
  return 1;
}

extern "C" __attribute__((visibility("default"))) void modavd_pt_pre_zygote_fork(void) {
  if (!Active()) return;
  // An app-zygote forks its children from here: no thread of ours may be left.
  __atomic_store_n(&g_stopping, 1, __ATOMIC_RELEASE);
  __atomic_store_n(&g_record_on, 0, __ATOMIC_RELEASE);
  g_plan.Stop();
  Futex(g_plan.gen_word(), FUTEX_WAKE_PRIVATE, INT32_MAX, nullptr);
  if (__atomic_load_n(&g_ctl_joinable, __ATOMIC_ACQUIRE) != 0) {
    pthread_join(g_ctl, nullptr);  // joins the workers itself
    __atomic_store_n(&g_ctl_joinable, 0, __ATOMIC_RELEASE);
  }
  __atomic_store_n(&g_plan_on, 0, __ATOMIC_RELEASE);
  __atomic_store_n(&g_active, 0, __ATOMIC_RELEASE);
  PT_LOG("stop: pid=%d preZygoteFork; off in this process and its children", static_cast<int>(getpid()));
}

extern "C" __attribute__((visibility("hidden"))) void modavd_pt_fork_prepare(int locks_held) {
  if (!ForkWatched()) return;
  const int saved_errno = errno;
  RealEnv env;
  const int64_t t0 = NowNs();
  LogForkWait(locks_held != 0 ? "guard(held)" : "guard",
              g_gate.GuardPrepare(&g_plan, &env, Tid(), locks_held != 0), t0);
  errno = saved_errno;
}

extern "C" __attribute__((visibility("hidden"))) void modavd_pt_fork_pause(void) {
  if (!Active() || !OwnProcess() || __atomic_load_n(&g_plan_on, __ATOMIC_ACQUIRE) == 0) return;
  // Renewed by every attempt; ended by modavd_pt_fork_resume when the guard lets go.
  g_plan.PauseUntil(NowNs() + 500000000);
}

extern "C" __attribute__((visibility("hidden"))) void modavd_pt_fork_resume(void) {
  if (!Active() || !OwnProcess() || __atomic_load_n(&g_plan_on, __ATOMIC_ACQUIRE) == 0) return;
  g_plan.EndTimedPause();
  Futex(g_plan.gen_word(), FUTEX_WAKE_PRIVATE, INT32_MAX, nullptr);
}
