#include <pthread.h>
#include <stdint.h>
#include <stdio.h>

#ifdef _WIN32
#include <windows.h>
#define yield_cpu() Sleep(0)
#else
#include <sched.h>
#define yield_cpu() sched_yield()
#endif

static volatile int ready;
static volatile int sink;

__attribute__((noinline)) static void diagnostic_stop(int marker)
{
    sink += marker;
}

static void *worker(void *arg)
{
    int marker = (int)(intptr_t)arg;
    unsigned char invalid[] = {0x80, 0xff, 0xfe};

    printf("worker-%c mark=%d: \350\257\212\346\226\255 "
           "path C:\\logs\\device literal=\\n\n",
           marker == 1 ? 'A' : 'B', marker);
    fwrite(invalid, 1, sizeof(invalid), stdout);
    fputc('\n', stdout);
    fflush(stdout);

    __sync_fetch_and_add(&ready, 1);
    while (ready < 2) {
        yield_cpu();
    }

    diagnostic_stop(marker);
    return NULL;
}

int main(void)
{
    pthread_t first;
    pthread_t second;

    pthread_create(&first, NULL, worker, (void *)(intptr_t)1);
    pthread_create(&second, NULL, worker, (void *)(intptr_t)2);
    pthread_join(first, NULL);
    pthread_join(second, NULL);

    printf("done sink=%d\n", sink);
    return 0;
}
