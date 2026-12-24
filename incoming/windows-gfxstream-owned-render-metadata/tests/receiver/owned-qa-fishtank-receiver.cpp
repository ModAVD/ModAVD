// SPDX-License-Identifier: Apache-2.0
// Explicit four-frame private owned-fixture receptor. Ordinary emulator
// window initialization and RGB presenter are never redirected implicitly.
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <cstdio>
#include <filesystem>
#include <limits>
#include <stdexcept>
#include <cstring>
#include <string_view>
#include "dlss-host-presenter.h"
#include "owned-qa-private-transport.h"

namespace {
using namespace modavd::qa;
HANDLE inheritedPipe(const char* arg) {
    if (!arg || !*arg) throw std::runtime_error("missing inherited pipe");
    uintptr_t number=0;
    for (auto p=arg; *p; ++p) {
        if (*p<'0'||*p>'9'||number>(std::numeric_limits<uintptr_t>::max()-unsigned(*p-'0'))/10)
            throw std::runtime_error("invalid inherited pipe");
        number=number*10+unsigned(*p-'0');
    }
    HANDLE h=reinterpret_cast<HANDLE>(number);
    DWORD flags=0;
    if (!h||h==INVALID_HANDLE_VALUE||!GetHandleInformation(h,&flags)||
         !(flags&HANDLE_FLAG_INHERIT)||GetFileType(h)!=FILE_TYPE_PIPE)
        throw std::runtime_error("private inherited pipe required");
    return h;
}
class QaWindow {
    HWND hwnd=nullptr;
public:
    QaWindow(){
        hwnd=CreateWindowExW(WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW,L"STATIC",
            L"ModAVD owned QA DLSS",WS_POPUP,0,0,640,360,nullptr,nullptr,
            GetModuleHandleW(nullptr),nullptr);
        if (!hwnd) throw std::runtime_error("owned QA window creation");
    }
    ~QaWindow(){if(hwnd)DestroyWindow(hwnd);}
    HWND get() const {return hwnd;}
};
}
extern "C" int modavdOwnedQaReceiver(int argc,char** argv) {
    try {
        if (argc!=5) throw std::runtime_error("owned QA receiver arguments");
        OwnedQaHandle in(inheritedPipe(argv[2]));
        const auto outHandle=inheritedPipe(argv[3]);
        if (outHandle==in.get()) throw std::runtime_error("distinct private pipes required");
        OwnedQaHandle out(outHandle);
        const auto sdk=std::filesystem::path(argv[4]);
        if (!sdk.is_absolute() || !std::filesystem::is_directory(sdk))
            throw std::runtime_error("explicit absolute signed runtime directory required");
        // Backend opens explicit endpoint before authorized guest VkCreateDevice.
        // Allow a bounded cold QEMU boot; no discoverable named IPC endpoint.
        Hello hello{};pipeRead(in.get(),hello.data(),sizeof(hello),nullptr,120000);
        if (hello[0]!=kHello||hello[3]!=GetCurrentProcessId()||(!hello[1]&&!hello[2]))
            throw std::runtime_error("private receiver handshake");
        const Nonce nonce{hello[1],hello[2]};
        const Hello ack{kHelloAck,nonce[0],nonce[1],GetCurrentProcessId()};
        pipeWrite(out.get(),ack.data(),sizeof(ack));
        QaWindow window;
        modavd::DlssHostPresenter presenter;
        presenter.openOwnedQa(window.get(),sdk.wstring());
        fprintf(stderr,"MODAVD_OWNED_QA_RECEIVER ready pid=%lu\n",GetCurrentProcessId());
        for(uint64_t id=1;id<=4;++id){
            Words packet{};
            pipeRead(in.get(),packet.data(),sizeof(packet),nullptr,id==1?180000:25000);
            auto frame=unpackOwnedFrame(packet,nonce,id);
            auto result=presenter.presentOwnedQaFrame(std::move(frame));
            const auto receipt=presenter.ownedQaReadbackReceipt();
            const Ack response{kReceipt,nonce[0],nonce[1],GetCurrentProcessId(),id,result.status,
                receipt.rgbHash,receipt.foreground,receipt.background,receipt.frameId};
            if(result.status||result.presented!=1||receipt.frameId!=id||
               receipt.width!=640||receipt.height!=360)
                throw std::runtime_error("actual QA DLSS output or Present failed");
            pipeWrite(out.get(),response.data(),sizeof(response));
            fprintf(stderr,"MODAVD_OWNED_QA_RECEIVER frame=%llu true_input=1 present=1 rgb=%016llx\n",
                static_cast<unsigned long long>(id),static_cast<unsigned long long>(receipt.rgbHash));
        }
        fprintf(stderr,"MODAVD_OWNED_QA_RECEIVER PASS frames=4\n");
        return 0;
    } catch(const std::exception& e) {
        fprintf(stderr,"MODAVD_OWNED_QA_RECEIVER rejected: %s\n",e.what());
        return 2;
    } catch(...) {return 2;}
}
