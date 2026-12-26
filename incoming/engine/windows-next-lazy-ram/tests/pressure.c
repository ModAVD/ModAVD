#include <stdio.h>
#include <stdint.h>
#include <time.h>
#include <sys/mman.h>
#include <unistd.h>
#define N (768u << 20)
double ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000. + t.tv_nsec * 1e-6;
}
int main(void)
{
    volatile uint32_t *p = mmap(NULL, N, PROT_READ | PROT_WRITE,
                                MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (p == MAP_FAILED) {
        return 2;
    }
    for (int pass = 0; pass < 2; pass++) {
        double t = ms();
        for (size_t i = 0; i < N / 4; i += 1024) {
            p[i] = (uint32_t)i + pass + 5;
        }
        double fill = ms() - t;
        t = ms();
        for (int k = 0; k < 10; k++) {
            for (size_t i = 0; i < N / 4; i += 1024) {
                if (p[i] != i + pass + 5) {
                    return 3;
                }
            }
        }
        printf("%d %.3f %.3f\n", pass, fill, (ms() - t) / 10);
        fflush(stdout);
        sleep(2);
        if (madvise((void *)p, N, MADV_DONTNEED)) {
            return 4;
        }
        if (!pass) {
            sleep(8);
        }
    }
    return munmap((void *)p, N);
}
