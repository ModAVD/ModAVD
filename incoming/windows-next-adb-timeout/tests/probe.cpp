// Copyright 2026 jinghero
#include "android/base/system/System.h"

#include <cstdio>
#include <fstream>
#include <string>
#include <thread>
#include <vector>

using android::base::RunOptions;
using android::base::System;

#define CHECK(test) do { if (!(test)) { \
    std::fprintf(stderr, "Failed line %d: %s\n", __LINE__, #test); return 1; \
} } while (0)

static bool running(DWORD pid) {
    HANDLE process = OpenProcess(SYNCHRONIZE, FALSE, pid);
    if (!process) return false;
    bool alive = WaitForSingleObject(process, 100) == WAIT_TIMEOUT;
    CloseHandle(process);
    return alive;
}

static DWORD readPid(const char* path) {
    DWORD pid = 0;
    std::ifstream(path) >> pid;
    return pid;
}

int main(int argc, char** argv) {
    if (argc == 2 && std::string(argv[1]) == "server") {
        // A daemon started by this client is shared by other instances.
        for (int i = 0; i < 200 && !std::ifstream("done"); ++i) Sleep(25);
        return 0;
    }
    if (argc > 2) {
        CHECK(argc == 8 && std::string(argv[5]) == "wait-for-device");
        std::ofstream("client.pid") << GetCurrentProcessId();
        if (std::string(argv[7]) == "sync && getprop sys.boot_completed 0") {
            puts("output");
            fflush(stdout);
            fputs("error\n", stderr);
            return 17;
        }
        if (std::string(argv[7]) == "svc power shutdown") {
            STARTUPINFOA startup{sizeof(startup)};
            PROCESS_INFORMATION child{};
            char command[] = "probe server";
            CHECK(CreateProcessA(argv[0], command, nullptr, nullptr, FALSE,
                                 CREATE_NO_WINDOW, nullptr, nullptr, &startup, &child));
            std::ofstream("server.pid") << child.dwProcessId;
            CloseHandle(child.hThread);
            CloseHandle(child.hProcess);
        }
        // Stand in for a client waiting indefinitely for a future boot.
        for (int i = 0; i < 160; ++i) {
            if (std::ifstream("connected")) {
                std::ofstream("late") << argv[7];
                break;
            }
            Sleep(25);
        }
        return 0;
    }

    RunOptions flags = RunOptions::WaitForCompletion | RunOptions::TerminateOnTimeout;
#ifndef BEFORE_FIX
    flags = flags | RunOptions::BindClientLifetime;
#endif
    std::vector<std::string> args{argv[0], "-s", "emulator-20020", "-P", "20049",
                                  "wait-for-device", "shell", "svc power shutdown"};
    DWORD code = 0, pid = 0;
    if (argc == 2) {
        // Simulate the window exiting with a rotation command still in flight.
        args.back() = "settings put system user_rotation 0";
        std::thread([&] {
            System::get()->runCommand(args, flags, 10000, &code, &pid);
        }).detach();
        for (int i = 0; i < 150 && !readPid("client.pid"); ++i) Sleep(20);
        ExitProcess(readPid("client.pid") ? 0 : 1);
    }
    CHECK(!System::get()->runCommand(args, flags | RunOptions::DumpOutputToFile,
                                     1000, &code, &pid, "timed out.txt"));
    DWORD client = readPid("client.pid"), server = readPid("server.pid");
    bool orphan = running(client);
    bool shared = running(server);
    std::ofstream("connected") << "1";
    std::ofstream("done") << "1";
    for (int i = 0; i < 50 && (running(server) || running(client)); ++i) Sleep(20);
    printf("timeout: direct=%d orphan=%d shared=%d late=%d\n",
           pid == client, orphan, shared, !!std::ifstream("late"));
    CHECK(client && client == pid && !orphan && shared && !std::ifstream("late"));
    CHECK(DeleteFileA("timed out.txt"));

    args.back() = "sync && getprop sys.boot_completed 0";
    CHECK(System::get()->runCommand(args, flags | RunOptions::DumpOutputToFile,
                                    2000, &code, &pid, "output log.txt"));
    std::ifstream log("output log.txt");
    std::string line;
    CHECK(code == 17 && std::getline(log, line) && line == "output");
    CHECK(std::getline(log, line) && line == "error");
    CHECK(!System::get()->runCommand(args, flags | RunOptions::DumpOutputToFile,
                                     2000, &code, &pid, "missing/output.txt"));
    puts("PASS: output, exit status, failed redirection");
    return 0;
}
