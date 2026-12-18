#include "android/skin/qt/guest-present-fps-wire.h"
#include <cassert>
#include <cstdio>
#include <string>
using namespace guest_present_fps_wire;
int main() {
    const std::string prefix(kPrefix);
    assert(!decode(true,prefix+"60"));       // Normal image data.
    assert(!decode(false,""));              // Old endpoint: empty.
    assert(!decode(false,"wrong version")); // Foreign control record.
    assert(!decode(false,prefix+""));
    assert(!decode(false,prefix+"0"));
    assert(!decode(false,prefix+"-1"));
    assert(!decode(false,prefix+"75x"));
    assert(!decode(false,prefix+"1000000000"));
    assert(!decode(false,"modavd.guest-present-fps.v2:48"));
    int actual=0;
    for(const auto& [format,payload]:{
           std::pair{true,prefix+"60"}, std::pair{false,prefix+"24"},
           std::pair{true,std::string("image pixels")},std::pair{false,std::string("")}}){
        if (const auto sample=decode(format,payload)) actual=*sample;
    }
    assert(actual==24); // Non-telemetry cannot erase/overwrite a valid sample.
    assert(decode(false,prefix+"48")==48 && decode(false,prefix+"1")==1);
    std::puts("old/new mixed stream, arbitrary pixels, version gate, numeric validity PASS");
}
