// Apple Silicon host acceptance. Execute two AArch64 instructions in a
// disposable guest. This is independent of Emulator, Android and the SDK.
#include <Hypervisor/Hypervisor.h>
#include <libkern/OSCacheControl.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

static bool success(const char *step, hv_return_t result) {
    if (result == HV_SUCCESS) return true;
    fprintf(stderr, "%s failed (0x%x)\n", step, (unsigned)result);
    return false;
}

int main(void) {
    const uint32_t guest[] = {
        0x91000400, // add x0, x0, #1
        0xd4000002, // hvc #0
    };
    const hv_ipa_t address = 0x40000000;
    const size_t size = (size_t)getpagesize();
    bool vm = false, mapped = false, created = false, passed = false;
    hv_vcpu_t cpu;
    hv_vcpu_exit_t *event = NULL;
    uint64_t value = 0;
    void *page = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (page == MAP_FAILED) {
        perror("mmap");
        return 1;
    }
    memcpy(page, guest, sizeof(guest));
    sys_icache_invalidate(page, sizeof(guest));
    vm = success("hv_vm_create", hv_vm_create(NULL));
    if (!vm) goto done;
    mapped = success("hv_vm_map", hv_vm_map(page, address, size, HV_MEMORY_READ | HV_MEMORY_EXEC));
    if (!mapped) goto done;
    created = success("hv_vcpu_create", hv_vcpu_create(&cpu, &event, NULL));
    if (!created) goto done;
    // EL1h with interrupts masked. The guest can only read and execute its page.
    if (!success("set CPSR", hv_vcpu_set_reg(cpu, HV_REG_CPSR, 0x3c5)) ||
        !success("set PC", hv_vcpu_set_reg(cpu, HV_REG_PC, address)) ||
        !success("set X0", hv_vcpu_set_reg(cpu, HV_REG_X0, 41)) ||
        !success("hv_vcpu_run", hv_vcpu_run(cpu)) ||
        !success("read X0", hv_vcpu_get_reg(cpu, HV_REG_X0, &value))) goto done;
    passed = event && event->reason == HV_EXIT_REASON_EXCEPTION &&
             (event->exception.syndrome >> 26) == 0x16 && value == 42;
    if (!passed) fprintf(stderr, "Unexpected guest exit or register value\n");

done:
    if (created && !success("hv_vcpu_destroy", hv_vcpu_destroy(cpu))) passed = false;
    if (mapped && !success("hv_vm_unmap", hv_vm_unmap(address, size))) passed = false;
    if (vm && !success("hv_vm_destroy", hv_vm_destroy())) passed = false;
    if (munmap(page, size)) {
        perror("munmap");
        return 1;
    }
    if (!passed) return 1;
    printf("{\"guest_arch\":\"arm64\",\"exit\":\"hvc\",\"x0\":%llu,\"page_bytes\":%zu}\n",
           (unsigned long long)value, size);
    return 0;
}
