#include "latest-frame-mailbox.h"
#include <atomic>
#include <cassert>
#include <iostream>
#include <thread>
using android::skin::LatestFrameMailbox;

int main() {
    LatestFrameMailbox<int> box;
    int posts = 0;
    for (int i=0; i<10000; ++i) posts += box.offer(i);
    assert(posts==1);
    const auto item = box.take();
    assert(item && *item==9999);
    assert(box.takeDrops()==9999);
    assert(box.offer(10000));
    assert(!box.offer(10001));
    assert(box.take().value()==10001);
    assert(box.takeDrops()==1);
    assert(box.offer(10002));
    box.cancel();
    assert(!box.take());
    assert(box.takeDrops()==1);
    assert(box.offer(10003));
    assert(box.take().value()==10003);
    box.close();
    assert(!box.offer(10004));
    assert(!box.take());
    LatestFrameMailbox<int> threaded;
    std::atomic<int> queued{0};
    std::atomic<bool> done{false};
    constexpr int count=100000;
    std::thread producer([&] {
        for (int i=0; i<count; ++i) {
            if (threaded.offer(i)) {
                assert(queued.fetch_add(1)==0);
            }
        }
        done=true;
    });
    int previous=-1, received=0;
    while (!done || queued) {
        if (queued.exchange(0)==1) {
            const auto current=threaded.take();
            assert(current && *current>previous);
            previous=*current;
            ++received;
        } else std::this_thread::yield();
    }
    producer.join();
    assert(previous==count-1);
    const auto dropped=threaded.takeDrops();
    assert(dropped+received==count);
    std::cout<<"PASS: 10k blocked GUI offers, single drain, latest value, cancellation/close; 100k concurrent source events accounted for: "<<received<<" drained + "<<dropped<<" dropped\n";
}
