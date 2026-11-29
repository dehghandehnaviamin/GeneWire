/*
 * Benchmark-only launcher for the M13 component study (protocol v2).
 *
 * usage: rusage_launch REPORT PROGRAM [ARG...]
 *
 * Runs PROGRAM (an absolute path) with the inherited environment and stdio,
 * then writes one JSON line to REPORT: fork-to-reap wall seconds, the child's
 * user+system CPU seconds, its raw ru_maxrss and its exit status. Linux keeps
 * ru_maxrss across fork and execve, so a large parent would leak its own high
 * water mark into the child's figure; this launcher stays small and the study
 * measures the remaining floor with a no-op program.
 */
#include <fcntl.h>
#include <stdio.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc < 3) {
        return 125;
    }
    int fd = open(argv[1], O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    if (fd < 0) {
        return 125;
    }
    struct timespec began, ended;
    clock_gettime(CLOCK_MONOTONIC, &began);
    pid_t pid = fork();
    if (pid < 0) {
        return 125;
    }
    if (pid == 0) {
        execv(argv[2], argv + 2);
        _exit(127);
    }
    int status = 0;
    struct rusage usage;
    if (wait4(pid, &status, 0, &usage) != pid) {
        return 125;
    }
    clock_gettime(CLOCK_MONOTONIC, &ended);
    double elapsed = (double)(ended.tv_sec - began.tv_sec) + (ended.tv_nsec - began.tv_nsec) / 1e9;
    double cpu = (double)(usage.ru_utime.tv_sec + usage.ru_stime.tv_sec)
                 + (usage.ru_utime.tv_usec + usage.ru_stime.tv_usec) / 1e6;
    int code = WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
    FILE *report = fdopen(fd, "w");
    if (report == NULL) {
        return 125;
    }
    fprintf(report, "{\"elapsed_s\": %.9f, \"cpu_s\": %.6f, \"max_rss_raw\": %ld, \"exit\": %d}\n",
            elapsed, cpu, (long)usage.ru_maxrss, code);
    if (fclose(report) != 0) {
        return 125;
    }
    return code == 0 ? 0 : 1;
}
