/*
 * A small process tree used by the MI attachment-context tests.
 *
 * The program prints exactly one PARENT and one CHILD line.  The process ids
 * and the changing counter let an observer prove that a detach really let the
 * target continue and that a later attach stopped it at a different value.
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#include <windows.h>
#else
#include <signal.h>
#include <sys/types.h>
#include <unistd.h>
#endif

volatile unsigned long long counter;

#ifdef _WIN32
static DWORD process_id(void)
{
    return GetCurrentProcessId();
}

static void wait_a_little(void)
{
    Sleep(1);
}

static void spawn_child(const char *self)
{
    char command[MAX_PATH + 16];
    STARTUPINFOA startup;
    PROCESS_INFORMATION child;

    ZeroMemory(&startup, sizeof(startup));
    startup.cb = sizeof(startup);
    snprintf(command, sizeof(command), "\"%s\" --child", self);
    if (!CreateProcessA(NULL, command, NULL, NULL, FALSE, CREATE_NO_WINDOW,
                        NULL, NULL, &startup, &child)) {
        fprintf(stderr, "could not create child\n");
        exit(2);
    }
    printf("CHILD %lu\n", (unsigned long)child.dwProcessId);
    fflush(stdout);
    CloseHandle(child.hThread);
    CloseHandle(child.hProcess);
}
#else
static pid_t process_id(void)
{
    return getpid();
}

static void wait_a_little(void)
{
    usleep(1000);
}

static void spawn_child(void)
{
    pid_t child = fork();
    if (child < 0) {
        fprintf(stderr, "could not fork\n");
        exit(2);
    }
    if (child == 0) {
        for (;;) {
            counter++;
            wait_a_little();
        }
    }
    printf("CHILD %ld\n", (long)child);
    fflush(stdout);
}
#endif

__attribute__((noinline))
static void child_loop(void)
{
    for (;;) {
        counter++;
        wait_a_little();
    }
}

__attribute__((noinline))
static void parent_loop(void)
{
    for (;;) {
        counter++;
        wait_a_little();
    }
}

int main(int argc, char **argv)
{
    if (argc > 1 && strcmp(argv[1], "--child") == 0) {
        child_loop();
        return 0;
    }

    setvbuf(stdout, NULL, _IONBF, 0);
    printf("PARENT %ld\n", (long)process_id());
    fflush(stdout);
#ifdef _WIN32
    {
        char self[MAX_PATH];
        GetModuleFileNameA(NULL, self, MAX_PATH);
        spawn_child(self);
    }
#else
    spawn_child();
#endif
    parent_loop();
    return 0;
}
