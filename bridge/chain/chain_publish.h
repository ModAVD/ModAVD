/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// The part of the publication hook that runs before the translator's
// SetTranslatedAndUnlock: what is done ahead of the caller's lock, what decides
// whether the lock is taken at all, and what is done under it. The environment is
// a template parameter so that the host tests run this very code:
//
//   struct Env {
//     bool OwnProcess();          // false: a fork child that has not taken the state over
//     uint64_t MaxGuestSize();    // the translator's max_guest_size_ right now
//     bool DisablePending();      // somebody asked for a disable (a hook that may not lock)
//     int TakePendingDisable();   // ... its reason, cleared; 0 = none. Under the lock.
//     template <class F> void Locked(F f);   // run f holding the chain lock
//   };
//
// A heavy region always takes the lock (its exits are recorded and rewritten under
// it), but they are looked for first: until it is published the region's bytes
// belong to the publishing thread alone.
//
// Any other region (light code, wrappers) has nothing for Chainer::BeforePublish()
// to do unless its pc has a record that holds heavy code — the tripwire. That
// question needs no lock (Chainer::PublishNeedsLock(); a fence there and one in
// Chainer::AfterPublish() make sure a record given heavy code while it is asked is
// either seen here or not kept there). Three things still send
// such a region the locked way, where everything is as it was before this file:
//   - a fork child that has not taken the state over: taking the lock is what makes
//     it do so, and until then nothing else can be trusted;
//   - a pending disable: it is carried out under the lock, by the next publication;
//   - a record for this pc that holds heavy code.
// NOTES.md section 7.3 has the argument that skipping the lock otherwise changes
// nothing, counters included.
#ifndef MODAVD_BRIDGE_CHAIN_CHAIN_PUBLISH_H_
#define MODAVD_BRIDGE_CHAIN_CHAIN_PUBLISH_H_

#include <stdint.h>

#include "chain_table.h"

namespace modavd_chain {

struct PublishFront {
  uint32_t accepted = 0;  // direct exits the scanner accepted (0 when the lock was skipped)
  bool locked = false;    // the chain lock was taken
  bool disabled = false;  // chaining was off when the lock was released (false if skipped)
};

template <class Env>
inline PublishFront PublishBefore(Chainer* core, Env* env, uint64_t pc, uint64_t slot,
                                  uint64_t code, uint32_t size, bool heavy) {
  PublishFront r;
  const uint64_t translator_max = env->MaxGuestSize();
  PublishScan scan;
  bool need_lock = true;
  if (heavy) {
    core->ScanForPublish(code, size, &scan);
  } else if (env->OwnProcess() && !env->DisablePending()) {
    // Noted as the locked way notes it, so the widening the invalidation hooks use
    // (and the mgs= counter) does not depend on which way a publication went.
    core->NoteMaxGuestSize(translator_max);
    need_lock = core->PublishNeedsLock(pc);
  }
  if (!need_lock) return r;
  env->Locked([&] {
    const int pending = env->TakePendingDisable();
    if (pending != 0) core->DisableAll(pending);
    core->NoteMaxGuestSize(translator_max);
    r.accepted = core->BeforePublish(pc, slot, code, size, heavy, heavy ? &scan : nullptr);
    r.disabled = core->disabled();
  });
  r.locked = true;
  return r;
}

}  // namespace modavd_chain

#endif  // MODAVD_BRIDGE_CHAIN_CHAIN_PUBLISH_H_
