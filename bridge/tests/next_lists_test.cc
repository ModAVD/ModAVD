// Copyright 2026 qiyinxi
// SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)
//
// Host-only. The golden words are also checked by the Manager writer tests.
#include "../next/list_snapshot.h"

#include <stdlib.h>

#include <map>
#include <string>

namespace {
using namespace modavd_next;
using Props = std::map<std::string, std::string>;

int checks = 0;
void Check(bool ok, int line) {
  ++checks;
  if (ok) return;
  fprintf(stderr, "Next list check failed at line %d\n", line);
  exit(1);
}
#define CHECK(x) Check((x), __LINE__)

constexpr char kPkg[] = "org.example";
constexpr char kGolden[] = "1a00b014009a78c147d280a3026";
constexpr char kFirst[] = "debug.modavd.bridge.a.games.0";

struct Reader {
  Props props;
  std::string denied;
  std::string next;
  int marker_reads = 0;

  Read operator()(const char* key, char* dst, size_t cap) {
    if (key == denied) return Read::kError;
    if (!strcmp(key, kCurrent) && ++marker_reads == 2 && !next.empty()) props[key] = next;
    const auto it = props.find(key);
    if (it == props.end()) return Read::kMissing;
    if (it->second.size() >= cap) return Read::kError;
    memcpy(dst, it->second.c_str(), it->second.size() + 1);
    return Read::kFound;
  }
};

Reader Boot(const std::string& games) {
  Reader r;
  r.props = {{kBootKeys[0], games}, {kBootKeys[1], "0"}, {kBootKeys[2], "0"}};
  return r;
}

void Store(Reader* r, const std::string& marker, const std::string& games,
           const std::string& sig = "0", const std::string& chain = "0") {
  const std::string lists[] = {games, sig, chain};
  r->props[kCurrent] = marker;
  for (size_t i = 0; i < 3; ++i) {
    for (size_t j = 0; j < lists[i].size(); j += 90) {
      const std::string k = std::string("debug.modavd.bridge.") + marker[1] + "." +
                            kLists[i] + "." + std::to_string(j / 90);
      r->props[k] = lists[i].substr(j, 90);
    }
  }
}

void Fails(const Reader& r) {
  Membership m{true, true, true};
  CHECK(!ReadLists(r, kPkg, &m));
  CHECK(!m.games && !m.nosigsegv && !m.chain);
}

void Selection() {
  Membership m;
  Reader r = Boot("0");
  CHECK(ReadLists(r, kPkg, &m) && !m.games);
  CHECK(SelectedProcess(kPkg, kPkg));
  CHECK(SelectedProcess(kPkg, "org.example:worker"));
  CHECK(SelectedProcess(kPkg, "org.example_zygote"));
  CHECK(!SelectedProcess(kPkg, "org.example.other"));
  CHECK(!SelectedProcess(kPkg, "org.example:"));
  CHECK(!SelectedProcess(kPkg, "org.example:bad name"));
  CHECK(!SelectedProcess(kPkg, "zygote64"));
  CHECK(!SelectedProcess(nullptr, kPkg));
  CHECK(!SelectedProcess(kPkg, nullptr));
  Store(&r, kGolden, kPkg, "org.fast,org.example", "org.chain");
  CHECK(ReadLists(r, kPkg, &m) && m.games && m.nosigsegv && !m.chain);
  CHECK(ReadLists(r, "org.chain", &m) && m.chain && !m.games && !m.nosigsegv);
  CHECK(ReadLists(r, "org.fast", &m) && m.nosigsegv && !m.games && !m.chain);
  CHECK(ReadLists(r, "org.exam", &m) && !m.games);
  CHECK(ReadLists(r, "org.example.other", &m) && !m.games);
  CHECK(ReadLists(r, "org.example:worker", &m) && !m.games);
  r.props[kBootKeys[0]] = kPkg;
  Store(&r, "1b0010010010d865a50ad523f0d", "0");
  CHECK(ReadLists(r, kPkg, &m) && !m.games && !m.nosigsegv && !m.chain);
  // Restart: the nonpersistent bank disappears and only this boot counts.
  CHECK(ReadLists(Boot(kPkg), kPkg, &m) && m.games);
}

void Broken() {
  Reader r = Boot(kPkg);
  for (const char* key : kBootKeys) {
    Reader bad = r;
    bad.props.erase(key);
    Fails(bad);
    bad.props[key] = kPkg + std::string(",bad");
    Fails(bad);
    bad.props[key] = std::string(1025, 'a');
    Fails(bad);
  }
  Reader bad = r;
  bad.denied = kCurrent;
  Fails(bad);
  bad = r;
  bad.next = kGolden;  // appeared during the read
  Fails(bad);
  Store(&r, kGolden, kPkg, "org.fast,org.example", "org.chain");
  for (const auto& p : r.props) {
    bad = r;
    bad.denied = p.first;
    Fails(bad);
    bad = r;
    bad.props[p.first] = "";
    Fails(bad);
    if (p.first != kCurrent) {
      bad.props.erase(p.first);
      Fails(bad);
    }
  }
  for (const char* wrong : {"bad", "2a00b014009a78c147d280a3026", "1c00b014009a78c147d280a3026",
                            "1a00b014000a78c147d280a3026", "1a401014009a78c147d280a3026",
                            "1a00b014009a78c147d280a302g", "1a00b014009a78c147d280a30260"}) {
    bad = r;
    bad.props[kCurrent] = wrong;
    Fails(bad);
  }
  bad = r;
  bad.next = "1b00b014009a78c147d280a3026";
  Fails(bad);
  for (const char* v : {"org.otherxx", "org.exampl", "org.examplex"}) {
    bad = r;
    bad.props[kFirst] = v;  // equal-size corrupt, short, long
    Fails(bad);
  }
  // Correct hash, invalid third list: do not accept an earlier match.
  Store(&r, "1a00b001003d6b05d51ea15d5ca", kPkg, "0", "bad");
  Fails(r);
}

void Sizes() {
  Reader r = Boot("0");
  Membership m;
  size_t n = 90;
  for (const char* word : {"1a05a001001e369858a85685708", "1a05b0010015d1d67b9e8ba4e71",
                           "1a05c001001ee3b6b8eb37d15ca"}) {
    const std::string name = "o." + std::string(n++ - 2, 'a');
    Store(&r, word, name);
    CHECK(ReadLists(r, name.c_str(), &m) && m.games);
  }
  std::string full;
  for (char c = 'A'; c <= 'G'; ++c) {
    full += std::string("p") + c + "." + std::string(124, 'x') + ",";
  }
  full += "o." + std::string(122, 'z') + ",x.y";
  CHECK(full.size() == 1024);
  CHECK(ReadLists(Boot(full), "x.y", &m) && m.games);
  Store(&r, "1b400400400fd554501484ae265", full, full, full);
  CHECK(ReadLists(r, "x.y", &m) && m.games && m.nosigsegv && m.chain);
  r.props.erase("debug.modavd.bridge.b.chain.11");
  Fails(r);
}
}  // namespace

int main() {
  Selection();
  Broken();
  Sizes();
  printf("Next lists: %d checks passed\n", checks);
}
