/* RFC 0009 F09/F11 decoder probe: records what the supervised decoder child
 * inherits, then behaves as an empty successful decoder.
 *
 * Written to probe.json in the working directory after stdin reaches EOF:
 * the blocked signal mask, whether SIGPIPE/SIGTERM/SIGINT have their default
 * action, inherited descriptors above 2, session and process-group
 * leadership, argv and the complete environment. Test-only; compiled by
 * tests/test_fetch_entry_points.py with the system C compiler.
 */
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <unistd.h>

extern char **environ;

static void string(FILE *out, const char *text) {
    fputc('"', out);
    for (const unsigned char *c = (const unsigned char *)text; *c; c++) {
        if (*c == '"' || *c == '\\') {
            fprintf(out, "\\%c", *c);
        } else if (*c < 0x20 || *c >= 0x7f) {
            fprintf(out, "\\u%04x", *c);
        } else {
            fputc(*c, out);
        }
    }
    fputc('"', out);
}

int main(int argc, char **argv) {
    sigset_t mask;
    unsigned long blocked = 0;
    struct sigaction action;
    int numbers[3] = {SIGPIPE, SIGTERM, SIGINT};
    int defaults[3];
    int descriptors[64];
    int count = 0;
    char buffer[65536];
    FILE *out;

    sigprocmask(SIG_BLOCK, NULL, &mask);
    for (int number = 1; number < 32; number++) {
        if (sigismember(&mask, number) == 1) {
            blocked |= 1UL << number;
        }
    }
    for (int i = 0; i < 3; i++) {
        sigaction(numbers[i], NULL, &action);
        defaults[i] = action.sa_handler == SIG_DFL;
    }
    for (int fd = 3; fd < 4096 && count < 64; fd++) {
        if (fcntl(fd, F_GETFD) != -1) {
            descriptors[count++] = fd;
        }
    }
    int session_leader = getsid(0) == getpid();
    int group_leader = getpgrp() == getpid();
    while (read(0, buffer, sizeof buffer) > 0) {
    }
    out = fopen("probe.json", "w");
    if (out == NULL) {
        return 2;
    }
    fprintf(out, "{\"blocked\": %lu, \"default\": [%d, %d, %d], \"descriptors\": [", blocked,
            defaults[0], defaults[1], defaults[2]);
    for (int i = 0; i < count; i++) {
        fprintf(out, "%s%d", i ? ", " : "", descriptors[i]);
    }
    fprintf(out, "], \"session_leader\": %s, \"group_leader\": %s, \"argv\": [",
            session_leader ? "true" : "false", group_leader ? "true" : "false");
    for (int i = 0; i < argc; i++) {
        if (i) {
            fputs(", ", out);
        }
        string(out, argv[i]);
    }
    fputs("], \"environ\": [", out);
    for (char **item = environ; *item; item++) {
        if (item != environ) {
            fputs(", ", out);
        }
        string(out, *item);
    }
    fputs("]}\n", out);
    return fclose(out) == 0 ? 0 : 3;
}
