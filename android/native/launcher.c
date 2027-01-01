/*
 * Minimal launcher for proot inside the app process.
 *
 * Sets PR_SET_PDEATHSIG so proot (and through PTRACE_O_EXITKILL its guest
 * processes) is killed if the Android app process dies, detaches into its own
 * session/process group for clean teardown, records the PID for the Kotlin
 * shell, then execs proot.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/types.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: %s <proot-executable> [args...]\n", argv[0]);
        return 2;
    }
    pid_t parent = getppid();
    if (prctl(PR_SET_PDEATHSIG, SIGKILL) != 0) {
        fprintf(stderr, "prctl(PR_SET_PDEATHSIG) failed: %s\n", strerror(errno));
        return 3;
    }
    if (getppid() != parent) {
        /* Parent already exited before PDEATHSIG was installed. */
        _exit(0);
    }
    setsid();
    prctl(PR_SET_NAME, "tgmsg-proot", 0, 0, 0);

    /* Record our PID for the Android shell (proot keeps the same PID). */
    const char *pid_file = getenv("TGMSG_PID_FILE");
    if (pid_file != NULL && pid_file[0] != '\0') {
        int fd = open(pid_file, O_WRONLY | O_CREAT | O_TRUNC, 0600);
        if (fd >= 0) {
            char pid_buf[32];
            int length = snprintf(pid_buf, sizeof(pid_buf), "%d\n", (int)getpid());
            if (length > 0) {
                ssize_t ignored = write(fd, pid_buf, (size_t)length);
                (void)ignored;
            }
            close(fd);
        }
    }

    execv(argv[1], &argv[1]);
    fprintf(stderr, "execv(%s) failed: %s\n", argv[1], strerror(errno));
    return 127;
}
