#include "goldfish/display/guest_present_meter.h"
#include <cassert>
#include <chrono>
#include <cstdio>
using namespace std::chrono;
using goldfish::display::GuestPresentMeter;
int main() {
 const auto start=GuestPresentMeter::Clock::time_point{}+minutes(1);
 GuestPresentMeter meter;
 assert(meter.Read().last_committed_fps==0);
 for(int i=0;i<24;++i) meter.Record(start+microseconds(i*1000000/24));
 assert(meter.Read().last_committed_fps==0 && meter.Read().submitted==24);
 for(int i=0;i<48;++i) meter.Record(start+seconds(1)+microseconds(i*1000000/48));
 assert(meter.Read().last_committed_fps==24 && meter.Read().submitted==72);
 meter.Record(start+seconds(2));
 assert(meter.Read().last_committed_fps==48 && meter.Read().submitted==73);
 for(int i=0;i<1024;++i) assert(meter.Read().last_committed_fps==48 && meter.Read().submitted==73);
 meter.Record(start+hours(3));
 assert(meter.Read().last_committed_fps==1 && meter.Read().submitted==74);
 for(int i=1;i<60;++i) meter.Record(start+hours(3)+microseconds(i*1000000/60));
 meter.Record(start+hours(3)+seconds(1));
 assert(meter.Read().last_committed_fps==60 && meter.Read().submitted==134);
 assert(goldfish_read_primary_guest_present_stats().submitted==0);
 goldfish_record_primary_guest_present();
 assert(goldfish_read_primary_guest_present_stats().submitted==1);
 assert(goldfish_read_primary_guest_present_stats().last_committed_fps==0);
 std::puts("canonical virtio meter: 24/48/60, last-real across idle, natural bucket 1, C ABI PASS");
}
