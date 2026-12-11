// Copyright 2026 qiyinxi
// SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)
//
// Editing the translator's comma-separated flag list (ModAVD/ModAVD#488), and taking
// the package name out of initialize()'s private_dir.  Pure string work with no libc
// beyond <string.h>, so the shim (NDK, no STL) and the host test
// (bridge/nbshim/test/flag_edit_test.cc, plain g++) compile the same code.

#ifndef MODAVD_NBSHIM_FLAG_EDIT_H_
#define MODAVD_NBSHIM_FLAG_EDIT_H_

#include <stddef.h>
#include <string.h>

namespace modavd_nb {

// DropFlag writes `flags` without every token equal to `flag` into out (cap bytes, NUL
// included) and returns true when at least one such token was there.  Tokens are split
// on ',' and compared whole and as written (the translator does not trim either);
// empty tokens are left out of the result, the order of the rest is kept.  It returns
// false, and the caller keeps the translator's own value, when the token is not there,
// when an argument is null or empty, or when the result would not fit (out then holds
// an empty string).
inline bool DropFlag(const char* flags, const char* flag, char* out, size_t cap) {
  if (out == nullptr || cap == 0) return false;
  out[0] = '\0';
  if (flags == nullptr || flag == nullptr || flag[0] == '\0') return false;
  const size_t flag_len = strlen(flag);
  size_t used = 0;
  bool dropped = false;
  const char* p = flags;
  for (;;) {
    const char* comma = strchr(p, ',');
    const size_t len = comma != nullptr ? static_cast<size_t>(comma - p) : strlen(p);
    if (len == flag_len && strncmp(p, flag, len) == 0) {
      dropped = true;
    } else if (len > 0) {
      const size_t need = (used > 0 ? 1 : 0) + len;
      if (used + need + 1 > cap) {
        out[0] = '\0';
        return false;
      }
      if (used > 0) out[used++] = ',';
      memcpy(out + used, p, len);
      used += len;
      out[used] = '\0';
    }
    if (comma == nullptr) break;
    p = comma + 1;
  }
  if (!dropped) out[0] = '\0';
  return dropped;
}

// PropertyNameFor writes prefix followed by pkg into out (cap bytes, NUL included);
// false when it does not fit or an argument is missing.
inline bool PropertyNameFor(const char* prefix, const char* pkg, char* out, size_t cap) {
  if (out == nullptr || cap == 0) return false;
  out[0] = '\0';
  if (prefix == nullptr || pkg == nullptr || pkg[0] == '\0') return false;
  const size_t a = strlen(prefix);
  const size_t b = strlen(pkg);
  if (a + b + 1 > cap) return false;
  memcpy(out, prefix, a);
  memcpy(out + a, pkg, b);
  out[a + b] = '\0';
  return true;
}

// Buffer for a package name taken from initialize()'s private_dir: the longest package
// the companion's gate list looks up (modavd_gate::kMaxPackageLen, 255) plus the NUL.
// Android refuses package names past 223 characters, so every real one fits; with 128
// bytes a long but valid package was dropped here and its per-package properties were
// never read (ModAVD/ModAVD#515).
constexpr size_t kPackageCap = 256;

// The package name out of the app's code-cache directory, which is what ART passes
// to initialize(): /data/user/<n>/<pkg>/code_cache.  False for anything that does
// not look like that, or a package that does not fit in cap bytes with its NUL; the
// caller then keeps today's behaviour.  Never writes a cut-off name.
inline bool PackageFromPrivateDir(const char* dir, char* out, size_t cap) {
  static constexpr char kCodeCache[] = "/code_cache";
  if (out == nullptr || cap == 0) return false;
  out[0] = '\0';
  if (dir == nullptr) return false;
  size_t end = strlen(dir);
  while (end > 0 && dir[end - 1] == '/') --end;
  const size_t kc = sizeof(kCodeCache) - 1;
  if (end < kc || strncmp(dir + end - kc, kCodeCache, kc) != 0) return false;
  end -= kc;
  size_t start = end;
  while (start > 0 && dir[start - 1] != '/') --start;
  const size_t len = end - start;
  if (len == 0 || len >= cap) return false;
  bool dot = false;
  for (size_t i = start; i < end; ++i) {
    const char c = dir[i];
    if (c == '.') {
      dot = true;
    } else if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
                 c == '_')) {
      return false;
    }
  }
  if (!dot) return false;
  memcpy(out, dir + start, len);
  out[len] = '\0';
  return true;
}

}  // namespace modavd_nb

#endif  // MODAVD_NBSHIM_FLAG_EDIT_H_
