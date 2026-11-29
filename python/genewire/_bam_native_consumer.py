"""Private native decode worker (RFC 0006); invoked only through the supervised BAM adapter."""
import sys


def main() -> int:
    from ._native import filter_bam_stdio

    reference, start, end = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    # BAM-only/reference admission and malformed-input rejection happen in Rust.
    return 0 if filter_bam_stdio(reference, start, end, 1) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        # Child stderr is deliberately not a channel for URLs or genomic records.
        raise SystemExit(1)
