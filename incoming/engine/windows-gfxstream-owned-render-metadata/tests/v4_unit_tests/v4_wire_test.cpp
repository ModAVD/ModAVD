// SPDX-License-Identifier: Apache-2.0
// Portable C++17 black-box unit test for modavd::capture_v4 wire protocol.
// Compiles on both Ubuntu (g++ -std=c++17) and Windows (clang-cl / cl).
// Include directory for capture-v4-wire.h must be passed via -I.

#include "capture-v4-wire.h"

#include <array>
#include <cstdint>
#include <cstdio>
#include <cstring>

namespace {

int gFailures = 0;

#define EXPECT_TRUE(expr)                                                     \
    do {                                                                      \
        if (!(expr)) {                                                        \
            std::fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__,      \
                         #expr);                                              \
            ++gFailures;                                                      \
        }                                                                     \
    } while (0)

#define EXPECT_FALSE(expr) EXPECT_TRUE(!(expr))
#define EXPECT_EQ(a, b) EXPECT_TRUE((a) == (b))

using namespace modavd::capture_v4;

Bundle makeValidBundle(uint64_t session, uint64_t capture, uint32_t slotIndex = 0) {
    Bundle b{};
    b.token = {session, capture};
    b.adapter = 0x10de1234ull;
    b.width = 1280;
    b.height = 720;
    b.sourceDepthWidth = 1382;
    b.sourceDepthHeight = 778;
    b.depthWriteDraws = 42;
    b.slotIndex = slotIndex;
    b.flags = ActualRenderExecution | ActualAnbPost | DepthKnown;
    b.conventions.depth = DepthConvention::Reversed;

    const uint64_t colorBytes = uint64_t(b.width) * b.height * 4;
    const uint64_t depthBytes = uint64_t(b.width) * b.height * 4;
    b.resources[0] = {Role::Color, Format::RGBA8Unorm, {100 + slotIndex * 10, 1},
                      {200 + slotIndex * 10, 1}, colorBytes, colorBytes, 0x1001 + slotIndex * 16};
    b.resources[1] = {Role::Depth, Format::R32Float, {101 + slotIndex * 10, 1},
                      {201 + slotIndex * 10, 1}, depthBytes, depthBytes, 0x1002 + slotIndex * 16};
    b.ready = {{300 + slotIndex * 10, 1}, capture, 0x1003 + slotIndex * 16};
    b.retired = {{301 + slotIndex * 10, 1}, capture, 0x1004 + slotIndex * 16};
    return b;
}

void testHandshakeRoundTripAndRejections() {
    constexpr uint32_t kEnginePid = 1111;
    constexpr uint32_t kReceiverPid = 2222;
    constexpr uint64_t kSession = 0xA1B2C3D4E5F60708ull;
    constexpr uint64_t kNonce = 0x1122334455667788ull;
    constexpr uint64_t kProcHandle = 0x4444ull;

    Hello hello{};
    hello.kind = Kind::Engine;
    hello.enginePid = kEnginePid;
    hello.capabilities = kHostFlowDoubleCopy;
    hello.session = kSession;
    EXPECT_TRUE(valid(hello));

    auto helloWire = encode(hello);
    Hello helloDec{};
    EXPECT_TRUE(decode(helloWire.data(), helloWire.size(), helloDec));
    EXPECT_EQ(helloDec.session, kSession);
    EXPECT_EQ(helloDec.capabilities, kHostFlowDoubleCopy);

    // Corrupt version / truncate
    auto badHello = helloWire;
    badHello[4] ^= 0xff;
    EXPECT_FALSE(decode(badHello.data(), badHello.size(), helloDec));
    EXPECT_FALSE(decode(helloWire.data(), helloWire.size() - 1, helloDec));

    EngineHandshake eng(helloDec, kReceiverPid, true);
    ReceiverHandshake rcv(helloDec, kEnginePid, kReceiverPid, true);

    Request req{};
    EXPECT_TRUE(rcv.request(req));
    auto reqWire = encode(req);
    Request reqDec{};
    EXPECT_TRUE(decode(reqWire.data(), reqWire.size(), reqDec));

    Control chal{};
    EXPECT_TRUE(eng.challenge(reqDec, kNonce, chal));
    auto chalWire = encode(chal);
    Control chalDec{};
    EXPECT_TRUE(decode(chalWire.data(), chalWire.size(), chalDec));
    EXPECT_TRUE(rcv.acceptChallenge(chalDec));

    Control proof{};
    EXPECT_TRUE(rcv.proof(kProcHandle, proof));
    auto proofWire = encode(proof);
    Control proofDec{};
    EXPECT_TRUE(decode(proofWire.data(), proofWire.size(), proofDec));

    Control ready{};
    EXPECT_TRUE(eng.acceptProof(
        proofDec,
        [&](uint64_t handle, uint32_t pid) {
            return handle == kProcHandle && pid == kReceiverPid;
        },
        ready));
    auto readyWire = encode(ready);
    Control readyDec{};
    EXPECT_TRUE(decode(readyWire.data(), readyWire.size(), readyDec));

    Control readyAck{};
    EXPECT_TRUE(rcv.acceptReady(readyDec, readyAck));
    EXPECT_TRUE(rcv.ackWritten(true));
    EXPECT_TRUE(eng.acceptReadyAck(readyAck));

    EXPECT_EQ(eng.admittedSession(), kSession);
    EXPECT_EQ(rcv.admittedSession(), kSession);

    // Negative: failed proof verification permanently poisons handshake
    EngineHandshake engFail(helloDec, kReceiverPid, true);
    Control c2{};
    EXPECT_TRUE(engFail.challenge(reqDec, kNonce, c2));
    Control r2{};
    EXPECT_FALSE(engFail.acceptProof(
        proofDec, [](uint64_t, uint32_t) { return false; }, r2));
    EXPECT_EQ(engFail.admittedSession(), 0u);
    EXPECT_FALSE(engFail.acceptReadyAck(readyAck));

    // Negative: candidateMode=false rejects immediately
    EngineHandshake engOff(helloDec, kReceiverPid, false);
    EXPECT_FALSE(engOff.challenge(reqDec, kNonce, c2));
}

void testBundleAndAckValidation() {
    constexpr uint64_t kSession = 0xCAFEBABE00000001ull;
    Bundle b = makeValidBundle(kSession, 1, 0);
    EXPECT_TRUE(valid(b));

    auto wire = encode(b);
    Bundle dec{};
    EXPECT_TRUE(decode(wire.data(), wire.size(), dec));
    EXPECT_EQ(dec.width, 1280u);
    EXPECT_EQ(dec.height, 720u);
    EXPECT_EQ(dec.sourceDepthWidth, 1382u);
    EXPECT_EQ(dec.sourceDepthHeight, 778u);
    EXPECT_EQ(dec.depthWriteDraws, 42u);
    EXPECT_EQ(dec.slotIndex, 0u);
    EXPECT_EQ(dec.conventions.depth, DepthConvention::Reversed);

    // Missing DepthKnown or 0 depthWriteDraws or invalid slotIndex rejected
    {
        Bundle bad = b;
        bad.flags &= ~DepthKnown;
        EXPECT_FALSE(valid(bad));
    }
    {
        Bundle bad = b;
        bad.depthWriteDraws = 0;
        EXPECT_FALSE(valid(bad));
    }
    {
        Bundle bad = b;
        bad.slotIndex = kMaxPendingBundles;
        EXPECT_FALSE(valid(bad));
    }
    // Duplicate handle or object ID rejected
    {
        Bundle bad = b;
        bad.resources[1].receiverHandle = bad.resources[0].receiverHandle;
        EXPECT_FALSE(valid(bad));
    }
    {
        Bundle bad = b;
        bad.retired.object.id = bad.ready.object.id;
        EXPECT_FALSE(valid(bad));
    }

    Ack ack{b.token, b.retired.object, b.retired.value, Disposition::AllGpuCopied};
    EXPECT_TRUE(matches(b, ack));
    auto ackWire = encode(ack);
    Ack ackDec{};
    EXPECT_TRUE(decode(ackWire.data(), ackWire.size(), ackDec));
    EXPECT_TRUE(matches(dec, ackDec));

    // Mismatched retired value rejected
    Ack badAck = ack;
    badAck.retiredValue += 1;
    EXPECT_FALSE(matches(dec, badAck));
}

void testMultiSlotLedger() {
    constexpr uint32_t kEnginePid = 1111;
    constexpr uint32_t kReceiverPid = 2222;
    constexpr uint64_t kSession = 0xDEADBEEF12345678ull;

    Hello hello{};
    hello.kind = Kind::Engine;
    hello.enginePid = kEnginePid;
    hello.capabilities = kHostFlowDoubleCopy;
    hello.session = kSession;
    EngineHandshake eng(hello, kReceiverPid, true);
    ReceiverHandshake rcv(hello, kEnginePid, kReceiverPid, true);
    Request req{};
    Control chal{}, proof{}, ready{}, ackCtrl{};
    EXPECT_TRUE(rcv.request(req));
    EXPECT_TRUE(eng.challenge(req, 0x9999ull, chal));
    EXPECT_TRUE(rcv.acceptChallenge(chal));
    EXPECT_TRUE(rcv.proof(0x5555ull, proof));
    EXPECT_TRUE(eng.acceptProof(proof, [](uint64_t, uint32_t) { return true; }, ready));
    EXPECT_TRUE(rcv.acceptReady(ready, ackCtrl));
    EXPECT_TRUE(rcv.ackWritten(true));
    EXPECT_TRUE(eng.acceptReadyAck(ackCtrl));

    Ledger ledger(eng);
    Bundle b0 = makeValidBundle(kSession, 10, 0);
    Bundle b1 = makeValidBundle(kSession, 11, 1);
    Bundle b2 = makeValidBundle(kSession, 12, 2);
    Bundle b3SameSlot = makeValidBundle(kSession, 13, 0);

    EXPECT_TRUE(ledger.offer(b0));
    EXPECT_TRUE(ledger.offer(b1));
    EXPECT_TRUE(ledger.offer(b2));
    // 4th concurrent frame or duplicate in-flight slot must be rejected
    EXPECT_FALSE(ledger.offer(b3SameSlot));

    // Confirm slot 0, then slot 0 can accept capture 13
    EXPECT_TRUE(ledger.confirm({b0.token, b0.retired.object, b0.retired.value, Disposition::AllGpuCopied}));
    EXPECT_TRUE(ledger.offer(b3SameSlot));
}

}  // namespace

int main() {
    testHandshakeRoundTripAndRejections();
    testBundleAndAckValidation();
    testMultiSlotLedger();
    if (gFailures == 0) {
        std::printf("v4_wire_test: ALL PASSED\n");
        return 0;
    }
    std::fprintf(stderr, "v4_wire_test: %d FAILURE(S)\n", gFailures);
    return 1;
}
