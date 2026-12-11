/* Copyright 2026 qiyinxi. SPDX-License-Identifier: AGPL-3.0-or-later. */
// Entry points of the experimental pretranslator (pt_runtime.cc), linked into the
// companion library.
//
// What it does: a process records which guest code got translated while it started
// (per module, as ELF offsets, in order of first appearance, and whether it reached
// the heavy tier) into <code_cache>/modavd-pt/<process>.ptm. The next start of the
// same process replays that list: once a recorded module is mapped with the same
// identity and has started running, K background threads ask the translator to
// translate those regions ahead of the game's threads -- light-only regions with
// TranslateRegionAtFirstGear, heavy ones straight up to the heavy tier with the
// translator's own gear-up sequence. Code is still generated and installed by the
// translator; nothing translated is ever stored.
//
// OFF unless the properties say otherwise:
//   modavd.pt              off | record | replay | auto   (read at zygote start: anything
//                          but off installs the publication hook; read again per process)
//   modavd.pt.target       comma-separated package names (exact; no default)
//   modavd.pt.threads      1..4 workers (default 1 below 4 online CPUs, else 2)
//   modavd.pt.nice         0..19 worker nice value (default 5)
//   modavd.pt.light        0: skip regions that only ever reached the light tier
//   modavd.pt.heavy        0: skip regions that reached the heavy tier
//   modavd.pt.heavy_at     gearup: order heavy jobs by when they were geared up
//                          (default: by first appearance)
//   modavd.pt.record_sec   10..3600 how long a recording runs (default 120)
//   modavd.pt.flush_sec    1..600 how often the recording is written (default 5)
//   modavd.pt.scan_sec     1..600 how long replay looks for the recorded modules (default 60)
//   modavd.pt.replay_sec   10..3600 when replay gives up on what is left (default 180)
//   modavd.pt.stats_sec    0..3600 a "modavd_pt" st line every N seconds (default 5)
//   modavd.pt.modules      comma-separated library file names that are recorded and
//                          replayed (a library inside an APK: its DT_SONAME); "*" all.
//                          Default libil2cpp.so,libunity.so,libmain.so: the game's
//                          own code, not the protection libraries or the system's
#ifndef MODAVD_BRIDGE_PRETRANS_PT_API_H_
#define MODAVD_BRIDGE_PRETRANS_PT_API_H_

#ifdef __cplusplus
extern "C" {
#endif

// Companion constructor, in zygote, after the chainer's install. Wraps the
// translator's SetTranslatedAndUnlock GOT slot (when it holds the original or the
// chainer's stand-in from this library) when modavd.pt is on and the translator is
// the one build the offsets were taken from. Returns 1 when the wrapper is in.
int modavd_pt_install(void);

// Shim, from the native bridge's initialize(), before the translator initialises.
// private_dir is what ART passes there: /data/user/<n>/<pkg>/code_cache.
int modavd_pt_on_initialize(const char* package, const char* private_dir);

// Shim, from preZygoteFork() in an app-zygote: stops and joins every thread of ours.
void modavd_pt_pre_zygote_fork(void);

// Companion fork guard, at every attempt to take the translator locks for a fork:
// workers start no new region for the next 500 ms (renewed by every attempt) or
// until modavd_pt_fork_resume, which the guard calls when it lets the locks go.
void modavd_pt_fork_pause(void);
void modavd_pt_fork_resume(void);

// Companion fork guard, in its host-fork prepare handler (it runs before ours):
// locks_held 0, before it tries the translator locks: pauses the workers for this
// fork and waits (up to 5 s) until none is inside the translator, so the cache can
// be quiescent and nothing they hold goes to the child; locks_held 1, when it holds
// the translator locks for this fork already: pauses without waiting (a worker may be
// blocked on one of them). Our own atfork parent handler ends the pause. See
// ForkGate in pt_plan.h.
void modavd_pt_fork_prepare(int locks_held);

#ifdef __cplusplus
}
#endif

#endif  // MODAVD_BRIDGE_PRETRANS_PT_API_H_
