// Copyright 2026 qiyinxi
// SPDX-License-Identifier: AGPL-3.0-or-later (https://www.gnu.org/licenses/agpl-3.0.html)

#ifndef MODAVD_NEXT_BOOT_LIST_H_
#define MODAVD_NEXT_BOOT_LIST_H_

#include <sys/system_properties.h>

#include "contract.h"

namespace modavd_next {

// Read-only properties can exceed PROP_VALUE_MAX. Consume the complete value
// within Bionic's callback; neither retain that pointer nor copy a prefix.
inline Match BootGames(const char* package, const char* process = nullptr) {
  struct Query {
    const char* package;
    const char* process;
    Match result;
  } query{package, process, Match::kDisabled};
  const prop_info* info = __system_property_find(kGames);
  if (info) {
    __system_property_read_callback(
        info, [](void* data, const char*, const char* value, uint32_t) {
          auto& q = *static_cast<Query*>(data);
          q.result = Games(value, q.package, q.process);
        }, &query);
  }
  return query.result;
}

}  // namespace modavd_next
#endif  // MODAVD_NEXT_BOOT_LIST_H_
