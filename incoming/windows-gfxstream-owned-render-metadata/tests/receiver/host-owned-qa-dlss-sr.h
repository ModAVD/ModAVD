// SPDX-License-Identifier: Apache-2.0
#pragma once
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <d3d12.h>
#include "sl.h"
#include <array>
#include <cstdint>
#include <memory>
#include "owned-qa-native-contract.h"
namespace modavd::qa {
bool validateOwnedQaFrameInfo(const OwnedQaFrameInfo&) noexcept;
// Direct queue, same LUID, exact typed resources (COMMON state at ownership
// transfer). Producer must signal ready before publish; consumer signals
// retired only after caller has submitted the recorded evaluation list.
// No external process enumeration, named handle lookup, env opt-in or IPC
// listener. Calls are reachable only via an explicit QA presenter entrypoint.
class HostOwnedQaDlssSr {
public:
 HostOwnedQaDlssSr();
 ~HostOwnedQaDlssSr();
 void open(ID3D12Device*,ID3D12CommandQueue*);
 void record(ID3D12GraphicsCommandList*,const sl::FrameToken&,OwnedQaFrame&&,ID3D12Resource* output);
 void submitted(uint32_t slot,uint64_t frameId);
 void close(); // caller has retired its queue before close
private:
 struct Impl;std::unique_ptr<Impl> impl;
};
}
