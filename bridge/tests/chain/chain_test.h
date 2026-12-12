/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Minimal test scaffolding for the chainer's host tests: no framework, one
// executable per file, exit code 0 only when every case passed.
#ifndef MODAVD_BRIDGE_TESTS_CHAIN_CHAIN_TEST_H_
#define MODAVD_BRIDGE_TESTS_CHAIN_CHAIN_TEST_H_

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#include <functional>
#include <string>
#include <vector>

namespace chain_test {

struct Case {
  const char* name;
  std::function<void()> body;
};

inline std::vector<Case>& Cases() {
  static std::vector<Case> cases;
  return cases;
}
inline int& Failures() {
  static int failures = 0;
  return failures;
}
inline long long& Checks() {
  static long long checks = 0;
  return checks;
}
inline int& Skipped() {
  static int skipped = 0;
  return skipped;
}

struct Registrar {
  Registrar(const char* name, std::function<void()> body) { Cases().push_back({name, body}); }
};

inline void Fail(const char* file, int line, const char* expr, const std::string& detail) {
  // Keep the output bounded when a loop fails a million times.
  if (++Failures() <= 40) {
    printf("    FAIL %s:%d  %s%s%s\n", file, line, expr, detail.empty() ? "" : "  ", detail.c_str());
  }
}

inline std::string Hex(uint64_t v) {
  char buf[32];
  snprintf(buf, sizeof(buf), "0x%llx", static_cast<unsigned long long>(v));
  return buf;
}

inline int RunAll(const char* suite) {
  setvbuf(stdout, nullptr, _IONBF, 0);  // keep what was printed if a case crashes
  int failed_cases = 0;
  for (const Case& c : Cases()) {
    const int before = Failures();
    const int skipped_before = Skipped();
    c.body();
    const bool ok = Failures() == before;
    if (!ok) ++failed_cases;
    printf("  [%s] %s\n", ok ? (Skipped() != skipped_before ? "SKIP" : " ok ") : "FAIL", c.name);
  }
  const int total = static_cast<int>(Cases().size());
  printf("%s: %d cases, %d passed, %d failed, %d skipped, %lld checks\n", suite, total,
         total - failed_cases - Skipped(), failed_cases, Skipped(), Checks());
  // Machine-readable line for run-host-tests.ps1.
  printf("RESULT %s cases=%d passed=%d failed=%d skipped=%d checks=%lld\n", suite, total,
         total - failed_cases - Skipped(), failed_cases, Skipped(), Checks());
  return failed_cases == 0 ? 0 : 1;
}

}  // namespace chain_test

#define CHAIN_TEST(name)                                                         \
  static void chain_test_body_##name();                                          \
  static chain_test::Registrar chain_test_reg_##name(#name, chain_test_body_##name); \
  static void chain_test_body_##name()

#define CHECK(cond)                                                     \
  do {                                                                  \
    ++chain_test::Checks();                                             \
    if (!(cond)) chain_test::Fail(__FILE__, __LINE__, #cond, "");       \
  } while (0)

#define CHECK_EQ(a, b)                                                                     \
  do {                                                                                     \
    ++chain_test::Checks();                                                                \
    const uint64_t chain_a_ = static_cast<uint64_t>(a);                                    \
    const uint64_t chain_b_ = static_cast<uint64_t>(b);                                    \
    if (chain_a_ != chain_b_) {                                                            \
      chain_test::Fail(__FILE__, __LINE__, #a " == " #b,                                   \
                       chain_test::Hex(chain_a_) + " vs " + chain_test::Hex(chain_b_));    \
    }                                                                                      \
  } while (0)

// A case that cannot run here (missing data) says so and counts as skipped.
#define SKIP(reason)                              \
  do {                                            \
    printf("    skipped: %s\n", (reason));        \
    ++chain_test::Skipped();                      \
    return;                                       \
  } while (0)

#endif  // MODAVD_BRIDGE_TESTS_CHAIN_CHAIN_TEST_H_
