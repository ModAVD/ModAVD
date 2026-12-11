/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Entry points of the in-process chainer (chain_runtime.cc), as seen by the
// companion library it is linked into and by the native-bridge shim.
//
// The chainer turns the direct exits between heavy-tier regions of
// ndk_translation 0.2.3 from "load the dispatch slot, jump through it" into direct
// jumps. It is experimental and OFF unless the properties say otherwise:
//
//   modavd.chain            0 / 1   master switch (default 0)
//   modavd.chain.stage      0..3    how far the hooks may go (default 0; anything else is 0)
//   modavd.chain.target     comma-separated package names (default: none)
//   modavd.chain.window_mb  size of the code-pool window in MiB, 32..2040 (default 1024)
//   modavd.chain.verify     0 / 1   extra self-checks and rcx-poisoning pads (default 0)
//   modavd.chain.stats_sec  N       one "modavd_chain" logcat line every N seconds (0: none);
//                                   the first lines of a process come sooner
//   modavd.chain.disable    1       running processes stop chaining; new ones do not start
//   modavd.chain.fastinv    0       every invalidation takes the chain lock (default: only
//                                   those that reach guest pages a target was ever recorded on)
//   modavd.chain.fastpub    0       every publication takes the chain lock and is scanned under
//                                   it (default: a light region takes it only when its pc has
//                                   heavy code recorded; a heavy one is scanned before the lock)
//
// modavd.chain and modavd.chain.verify are read when zygote starts.
#ifndef MODAVD_BRIDGE_CHAIN_CHAIN_API_H_
#define MODAVD_BRIDGE_CHAIN_CHAIN_API_H_

#ifdef __cplusplus
extern "C" {
#endif

// Companion constructor, in zygote. With modavd.chain=1 and the one translator
// build the offsets were taken from, points four of the translator's own GOT slots
// at forwarding wrappers. Touches nothing else; returns 1 when the wrappers are in.
int modavd_chain_install(void);

// Shim, from the native bridge's initialize() in a freshly forked app process,
// before the translator has translated anything there. Returns 1 when the chainer
// is now on for this process, 0 otherwise.
int modavd_chain_on_initialize(const char* package);

// Shim, from preZygoteFork() in an app-zygote. Every exit goes back to its stub
// and the chainer stays off in this process and its children.
void modavd_chain_pre_zygote_fork(void);

// Fork guard of the companion. trylock: 1 when the chain lock is now held for the
// fork (or there is nothing to hold), 0 when it is busy. unlock: releases it, in
// the parent or in the child.
int modavd_chain_fork_trylock(void);
void modavd_chain_fork_unlock(void);

#ifdef __cplusplus
}
#endif

#endif  // MODAVD_BRIDGE_CHAIN_CHAIN_API_H_
