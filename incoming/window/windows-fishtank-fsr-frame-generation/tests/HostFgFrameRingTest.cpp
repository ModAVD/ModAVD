// SPDX-License-Identifier: Apache-2.0
#include "android/skin/qt/host-fg-frame-ring.h"
#include <gtest/gtest.h>
using Ring=modavd::fg::FrameRing<4>;
Ring::Job job(uint64_t id,uint64_t prior,uint64_t gf,bool interp=true) {
    return {id,prior,gf,0,8.33f,interp};
}
TEST(HostFgFrameRingTest, OrderingFencePressureAndStop){
    // FIFO presentation with no midpoints from genuinely missing predecessors.
    Ring r;
    auto s0=*r.acquire(0,0);r.incoming();r.publish(s0,job(1,0,1,false));
    auto s1=*r.acquire(0,0);r.incoming();r.publish(s1,job(2,1,2));
    ASSERT_TRUE(*r.take()==s0&&!r.shouldInterpolate(s0));
    r.retire(s0,1,false,true);
    ASSERT_TRUE(*r.take()==s1&&r.shouldInterpolate(s1));
    r.retire(s1,2,true,true);
    r.reap(1,2);ASSERT_TRUE(r.slot(s1).state==Ring::State::Retired); // gen incomplete
    r.reap(2,1);ASSERT_TRUE(r.slot(s1).state==Ring::State::Retired); // present incomplete
    r.reap(2,2);ASSERT_TRUE(r.slot(s1).state==Ring::State::Free);

    // A later READY frame does not invalidate an otherwise valid midpoint.
    auto a=*r.acquire(2,2);r.incoming();r.publish(a,job(3,2,3));
    auto b=*r.acquire(2,2);r.incoming();r.publish(b,job(4,3,4));
    ASSERT_TRUE(*r.take()==a&&r.shouldInterpolate(a));
    r.retire(a,3,true,true);ASSERT_TRUE(*r.take()==b&&r.shouldInterpolate(b));
    r.retire(b,4,true,true);r.reap(4,4);

    // Saturation: retain in-flight and presenting surfaces; oldest READY
    // can be evicted only after generation completes, otherwise reject.
    a=*r.acquire(4,4);r.incoming();r.publish(a,job(5,4,5));
    b=*r.acquire(4,4);r.incoming();r.publish(b,job(6,5,6));
    auto c=*r.acquire(4,4);r.incoming();r.publish(c,job(7,6,7));
    auto d=*r.acquire(4,4);r.incoming();r.publish(d,job(8,7,8));
    ASSERT_TRUE(*r.take()==a&&r.shouldInterpolate(a));
    r.incoming();ASSERT_TRUE(!r.acquire(5,4)); // ready gen not completed
    auto e=*r.acquire(6,4);ASSERT_TRUE(e==b); // oldest ready complete; a untouched
    r.publish(e,job(9,8,9));
    ASSERT_TRUE(r.slot(a).state==Ring::State::Presenting);
    r.retire(a,5,true,true);
    ASSERT_TRUE(*r.take()==c&&!r.shouldInterpolate(c)); // predecessor six evicted
    r.retire(c,6,false,true);
    ASSERT_TRUE(*r.take()==d&&r.shouldInterpolate(d)); // source 9 ready, predecessor 7 presented
    r.retire(d,7,true,true);
    ASSERT_TRUE(*r.take()==e&&r.shouldInterpolate(e));
    r.retire(e,8,true,true);
    ASSERT_TRUE(r.stats().evictedReal==1&&r.stats().ringBusy==1);
    EXPECT_EQ(r.stats().deliveredReal,8u);
    EXPECT_EQ(r.stats().deliveredGenerated,6u);
    EXPECT_EQ(r.stats().skippedGenerated,2u); // evicted real 6 and missing predecessor for 7

    // Stop preserves live resources; late recording becomes retired.
    r.reap(9,8);
    auto f=*r.acquire(9,8);r.incoming();r.publish(f,job(10,9,10));
    auto g=*r.acquire(9,8);r.incoming();
    r.stop();ASSERT_TRUE(r.stopped()&&!r.take()&&!r.acquire(10,8));
    EXPECT_FALSE(r.shouldInterpolate(f));
    r.publish(g,job(11,10,11)); // producer submission racing stop
    r.reap(10,8);ASSERT_TRUE(r.slot(g).state==Ring::State::Retired);
    r.reap(11,8);ASSERT_TRUE(r.slot(g).state==Ring::State::Free);
    ASSERT_TRUE(r.stats().stoppedReal==2);

    // Recording/device error path still respects the outstanding fence.
    Ring broken;auto h=*broken.acquire(0,0);broken.incoming();broken.abandon(h,12);
    broken.stop();broken.reap(11,0);ASSERT_TRUE(broken.slot(h).state==Ring::State::Retired);
    broken.reap(12,0);ASSERT_TRUE(broken.slot(h).state==Ring::State::Free&&broken.stats().failedReal==1);
}
