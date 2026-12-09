/*
 * Runtime view-overlap demo for the read-only forensics package.
 *
 * The program exposes two measurement views over the same payload.  In phase
 * one both views name the same virtual range; after SIGUSR1 the second view is
 * redirected to an independent, byte-identical copy.  Nothing in the ELF's
 * static symbol table describes the relationship: it only exists while the
 * process runs, which is why forensics must observe live virtual addresses.
 *
 * Build: make -f makefile viewforensics_demo
 */

#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define VIEW_SIZE (4096u)

static unsigned char *g_shared = NULL;
static unsigned char *g_copy = NULL;
static unsigned char *g_view_b = NULL;
static volatile sig_atomic_t g_switched = 0;

static void on_user_signal(int signo)
{
    (void)signo;
    if (g_copy != NULL) {
        g_view_b = g_copy;
        g_switched = 1;
    }
}

static void print_view(const char *name, const unsigned char *view)
{
    printf(
        "VIEW %s start=%p size=%u head=0x%02x%02x%02x%02x\n",
        name,
        (const void *)view,
        VIEW_SIZE,
        view[0],
        view[1],
        view[2],
        view[3]
    );
}

int main(void)
{
    struct sigaction action;
    memset(&action, 0, sizeof(action));
    action.sa_handler = on_user_signal;
    sigaction(SIGUSR1, &action, NULL);

    g_shared = malloc(VIEW_SIZE);
    g_copy = malloc(VIEW_SIZE);
    if (g_shared == NULL || g_copy == NULL) {
        return 1;
    }
    for (unsigned index = 0; index < VIEW_SIZE; ++index) {
        g_shared[index] = (unsigned char)(index % 251u);
    }
    memcpy(g_copy, g_shared, VIEW_SIZE);

    g_view_b = g_shared;
    printf("pid=%ld\n", (long)getpid());
    print_view("view_a", g_shared);
    print_view("view_b", g_view_b);
    printf("phase=shared send SIGUSR1 to switch view_b to an independent copy\n");
    fflush(stdout);

    while (!g_switched) {
        pause();
    }

    print_view("view_a", g_shared);
    print_view("view_b", g_view_b);
    printf("phase=independent-copy bytes remain identical, ranges do not intersect\n");
    fflush(stdout);
    free(g_shared);
    free(g_copy);
    return 0;
}
