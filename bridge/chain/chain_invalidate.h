/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// The control flow of the hook around TranslationCache::InvalidateGuestRange, with
// the system behind a template parameter so that the host tests run the very code
// the companion library runs (invalidate_test.cc) and can count what it costs:
//
//   struct Env {
//     bool OwnProcess();        // false in a fork child that has not taken the
//                               // chainer's state over yet (chain_lock.h)
//     uint64_t MaxGuestSize();  // the translator's max_guest_size_, as of now
//     void Original();          // the translator's InvalidateGuestRange(start, end)
//     template <class F> void Locked(F f);  // f() holding the chain lock, the way
//                                           // every other hook holds it
//   };
//
// Two paths:
//   fast    no lock, no change to the signal mask: FastInvalidateBegin, Original,
//           FastInvalidateEnd. Taken when no target was ever recorded on the guest
//           pages the invalidation can reach (chain_table.h); if one is recorded
//           while the translator runs, the second half moves to the locked path
//           (one Locked() instead of two).
//   locked  Locked(BeforeInvalidate), Original, Locked(AfterInvalidate).
// Whenever the fast path cannot show it is equivalent, the locked one runs:
//   - a fork child that has not adopted the state: only taking the lock adopts it
//     (and turns chaining off there), so the lock must be taken;
//   - anything FastInvalidateBegin refuses (a range one ticket cannot describe,
//     a page with a target, no free ticket, the switch is off).
// With chaining off for good (kFastOff) both halves of the locked path return at
// once, so the call is forwarded as it is.
#ifndef MODAVD_BRIDGE_CHAIN_CHAIN_INVALIDATE_H_
#define MODAVD_BRIDGE_CHAIN_CHAIN_INVALIDATE_H_

#include <stdint.h>

#include "chain_table.h"

namespace modavd_chain {

template <class Env>
inline void InvalidateAround(Chainer* core, Env* env, uint64_t start, uint64_t end) {
  int why = Chainer::kWhyUnadopted;  // why the locked path runs, for the counters only
  if (env->OwnProcess()) {
    const int ticket = core->FastInvalidateBegin(start, end, env->MaxGuestSize(), &why);
    if (ticket == Chainer::kFastOff) {
      env->Original();
      return;
    }
    if (ticket >= 0) {
      env->Original();
      // Read again: it only grows, and the translator used the value it saw under
      // its own lock, which is no larger than what we see now.
      if (core->FastInvalidateEnd(ticket, start, end, env->MaxGuestSize())) return;
      env->Locked([&] { core->FastInvalidateFinish(ticket, start, end, env->MaxGuestSize()); });
      return;
    }
  }
  env->Locked([&] {
    core->CountFastRefusal(why);
    core->BeforeInvalidate(start, end, env->MaxGuestSize());
  });
  env->Original();
  env->Locked([&] { core->AfterInvalidate(start, end, env->MaxGuestSize()); });
}

}  // namespace modavd_chain

#endif  // MODAVD_BRIDGE_CHAIN_CHAIN_INVALIDATE_H_
