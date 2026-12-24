// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <windows.h>
#include <cstdint>
#include <cstddef>
#include <memory>
#include <string>
#include "host-fg-capabilities.h"
namespace modavd {
#ifdef MODAVD_HOST_OWNED_QA_FRAME_INPUT
namespace qa {struct OwnedQaFrame;struct OwnedQaOutputReceipt;}
#endif
HostFgCapabilities queryDlssCapabilities();
HostFgCapabilities queryDlssSrCapabilities();
class DlssHostPresenter {
public:
    struct Result { uint32_t presented=0; uint32_t status=0; };
    DlssHostPresenter();
    ~DlssHostPresenter();
    DlssHostPresenter(const DlssHostPresenter&)=delete;
    void open(HWND hwnd,unsigned w,unsigned h,const std::wstring& dir,unsigned multiplier,unsigned targetShortEdge=0);
    Result present(const uint8_t* pixels,size_t stride,bool reset,bool rgb888);
#ifdef MODAVD_HOST_OWNED_QA_FRAME_INPUT
    // No automatic guest discovery. Invoked only by an explicitly authorized
    // self-owned fixture bridge that transfers typed shared NT handles.
    void openOwnedQa(HWND hwnd,const std::wstring& dir);
    Result presentOwnedQaFrame(qa::OwnedQaFrame&& frame);
    qa::OwnedQaOutputReceipt ownedQaReadbackReceipt(); // self-owned QA test only
#endif
private:
    struct Impl;
    std::unique_ptr<Impl> impl;
};
}
