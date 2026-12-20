"""RFC 0006/0007 native filter truth: parity with the pysam worker on original synthetic BAM."""
from collections import Counter
import gzip
import os
from pathlib import Path
import random
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import zlib

import pysam
from pysam.libcbgzf import BGZFile

from genewire import analysis
from test_bam_semantics import ALIGNMENTS, CASES, records, write_fixture
from test_python_stream import client, service

EOF_BLOCK = bytes.fromhex("1f8b08040000000000ff0600424302001b0003000000000000000000")


PACKAGED_FILTER = Path(analysis.__file__).resolve().parent / analysis.DECODER_NAME


def run_native(data, reference, start, end, threads=1):
    """Run the decoder executable the product launches, from the installed package."""
    args = [str(PACKAGED_FILTER), reference, str(start), str(end), str(threads)]
    return subprocess.run(args, input=data, capture_output=True, timeout=60,
                          env={"PATH": os.defpath, "LC_ALL": "C", "LANG": "C"})


def run_pysam(data, reference, start, end):
    return subprocess.run([sys.executable, "-m", "genewire._bam_consumer", reference,
                           str(start), str(end)], input=data, capture_output=True, timeout=60)


def decoded(data, directory, name):
    path = Path(directory) / name
    path.write_bytes(data)
    with pysam.AlignmentFile(str(path), "rb") as bam:
        return bam.header.to_dict(), [r.to_string() for r in bam]


def bgzf(raw, directory, name="crafted.bam"):
    path = Path(directory) / name
    with BGZFile(str(path), "wb") as output:
        output.write(raw)
    return path.read_bytes()


def split_records(raw):
    """Return (header bytes, [record bytes without length prefix])."""
    l_text = struct.unpack_from("<i", raw, 4)[0]
    at = 8 + l_text
    n_ref = struct.unpack_from("<i", raw, at)[0]
    at += 4
    for _ in range(n_ref):
        l_name = struct.unpack_from("<i", raw, at)[0]
        at += 4 + l_name + 4
    header, items = raw[:at], []
    while at < len(raw):
        size = struct.unpack_from("<I", raw, at)[0]
        items.append(raw[at + 4:at + 4 + size])
        at += 4 + size
    return header, items


def join_records(header, items):
    return header + b"".join(struct.pack("<I", len(r)) + r for r in items)


def bgzf_frame(payload, level=6):
    """One BGZF block written here, not by HTSlib, so tests choose block edges."""
    deflate = zlib.compressobj(level, zlib.DEFLATED, -15)
    data = deflate.compress(payload) + deflate.flush()
    return (b"\x1f\x8b\x08\x04\x00\x00\x00\x00\x00\xff\x06\x00BC\x02\x00"
            + struct.pack("<H", 18 + len(data) + 8 - 1) + data
            + struct.pack("<II", zlib.crc32(payload), len(payload)))


def crafted_frame(data, crc, isize):
    """A BGZF block deflating `data` but declaring the given CRC32 and ISIZE."""
    deflate = zlib.compressobj(6, zlib.DEFLATED, -15)
    body = deflate.compress(data) + deflate.flush()
    return (b"\x1f\x8b\x08\x04\x00\x00\x00\x00\x00\xff\x06\x00BC\x02\x00"
            + struct.pack("<H", 18 + len(body) + 8 - 1) + body + struct.pack("<II", crc, isize))


def bgzf_cut(raw, cuts, level=6, eof=True):
    """BGZF whose blocks end at `cuts`; records and the header may straddle them."""
    blocks, start = [], 0
    for end in [*sorted(set(cuts)), len(raw)]:
        while end - start > 60000:
            blocks.append(bgzf_frame(raw[start:start + 60000], level))
            start += 60000
        if end > start:
            blocks.append(bgzf_frame(raw[start:end], level))
            start = end
    return b"".join(blocks) + (EOF_BLOCK if eof else b"")


def frames(data):
    found, at = [], 0
    while at < len(data):
        size = struct.unpack_from("<H", data, at + 16)[0] + 1
        found.append(data[at:at + size])
        at += size
    return found


def record_ends(header, items):
    ends, at = [], len(header)
    for item in items:
        at += 4 + len(item)
        ends.append(at)
    return ends


class NativeFilterTruthTests(unittest.TestCase):
    def assert_parity(self, data, reference, start, end, directory, threads=1):
        native = run_native(data, reference, start, end, threads)
        oracle = run_pysam(data, reference, start, end)
        self.assertEqual(native.stderr, b"")
        if oracle.returncode != 0:
            # Accepting what HTSlib rejects would be unsafe.
            self.assertNotEqual(native.returncode, 0)
            return None
        if native.returncode != 0:
            return "stricter"
        self.assertEqual(decoded(native.stdout, directory, "n.bam"),
                         decoded(oracle.stdout, directory, "o.bam"))
        return "equal"

    def test_b01_b12_full_field_header_and_multiplicity_parity(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / "source.bam"
            write_fixture(source)
            data = source.read_bytes()
            original = records(source)
            with pysam.AlignmentFile(str(source), "rb") as bam:
                header = bam.header.to_dict()
            for threads in (1, 4):
                for case, reference, start, end, expected in CASES:
                    with self.subTest(case=case, threads=threads):
                        result = run_native(data, reference, start, end, threads)
                        self.assertEqual((result.returncode, result.stderr), (0, b""))
                        out_header, actual = decoded(result.stdout, directory, "out.bam")
                        self.assertEqual(out_header, header)
                        self.assertEqual(Counter(x.split("\t")[0] for x in actual), Counter(expected))
                        self.assertEqual(Counter(actual), Counter(
                            x for x in original if x.split("\t")[0] in expected))
                        self.assertEqual(self.assert_parity(data, reference, start, end,
                                                            directory, threads), "equal")

    def test_output_record_bytes_match_htslib_reencoding(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / "source.bam"
            write_fixture(source)
            data = source.read_bytes()
            native = run_native(data, "chrSynthetic", 0, 1000)
            oracle = run_pysam(data, "chrSynthetic", 0, 1000)
            self.assertEqual(gzip.decompress(native.stdout), gzip.decompress(oracle.stdout))

    def test_multiblock_random_queries_match_pysam(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / "multi.bam"
            generator = random.Random(20261129)
            alignments = []
            for i in range(6000):
                cigar = generator.choice(["100M", "40M5D60M", "10S90M", "50M200N50M", "30M3I67M"])
                flag = generator.choice([0, 0, 0, 4, 16, 256, 1024])
                alignments.append((f"r{i}", flag, "chrSynthetic", i * 7, cigar,
                                   "".join(generator.choices("ACGT", k=100))))
            write_fixture(source, sorted(alignments, key=lambda a: a[3]))
            data = source.read_bytes()
            self.assertGreater(len(data), 65536)
            for start, end in [(0, 45000), (1234, 1235), (20000, 30000), (41990, 42000)]:
                for threads in (1, 3):
                    with self.subTest(start=start, threads=threads):
                        self.assertEqual(self.assert_parity(data, "chrSynthetic", start, end,
                                                            directory, threads), "equal")

    def test_mapped_without_cigar_is_excluded(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / "no-cigar.bam"
            header = pysam.AlignmentHeader.from_dict({"SQ": [{"SN": "chr", "LN": 1000}]})
            with pysam.AlignmentFile(str(source), "wb", header=header) as output:
                record = pysam.AlignedSegment(header)
                record.query_name = "mapped-no-cigar"; record.flag = 0
                record.reference_id = 0; record.reference_start = 10
                record.query_sequence = "ACGT"
                output.write(record)
            result = run_native(source.read_bytes(), "chr", 0, 100)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(decoded(result.stdout, directory, "n.bam")[1], [])
            self.assertEqual(self.assert_parity(source.read_bytes(), "chr", 0, 100, directory), "equal")

    def test_duplicate_reference_names_select_every_matching_id(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / "dup.bam"
            header = pysam.AlignmentHeader.from_dict({"SQ": [{"SN": "chr", "LN": 1000}, {"SN": "chr", "LN": 900}]})
            with pysam.AlignmentFile(str(source), "wb", header=header) as output:
                for tid in (0, 1):
                    record = pysam.AlignedSegment(header)
                    record.query_name = f"on{tid}"; record.flag = 0; record.reference_id = tid
                    record.reference_start = 5; record.cigarstring = "4M"; record.query_sequence = "ACGT"
                    output.write(record)
            self.assertEqual(self.assert_parity(source.read_bytes(), "chr", 0, 100, directory), "equal")

    def test_long_cigar_cg_records_match_pysam(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / "long.bam"
            header = pysam.AlignmentHeader.from_dict({"SQ": [{"SN": "chr", "LN": 1000000}]})
            with pysam.AlignmentFile(str(source), "wb", header=header) as output:
                record = pysam.AlignedSegment(header)
                record.query_name = "long"; record.flag = 0; record.reference_id = 0
                record.reference_start = 100
                record.cigartuples = [(0, 1), (1, 1)] * 35000
                record.query_sequence = "A" * 70000
                output.write(record)
            raw = gzip.decompress(source.read_bytes())
            _, items = split_records(raw)
            self.assertEqual(struct.unpack_from("<H", items[0], 12)[0], 2)  # placeholder CIGAR
            for start, end in [(0, 101), (35099, 35100), (35100, 35101)]:
                with self.subTest(start=start):
                    self.assertEqual(self.assert_parity(source.read_bytes(), "chr", start, end, directory), "equal")

    def test_rejections_are_never_more_lenient_than_htslib(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / "source.bam"
            write_fixture(source)
            data = source.read_bytes()
            raw = gzip.decompress(data)
            header, items = split_records(raw)

            def patched(index, offset, fmt, value):
                copy = [bytearray(r) for r in items]
                struct.pack_into(fmt, copy[index], offset, value)
                return bgzf(join_records(header, [bytes(r) for r in copy]), directory)

            mislabeled = b"@HD\tVN:1.6\n@SQ\tSN:chrSynthetic\tLN:1000\n"
            cases = {
                "unknown-reference": (data, "absent"),
                "mislabeled-SAM": (mislabeled, "chrSynthetic"),
                "empty-input": (b"", "chrSynthetic"),
                "truncated-mid-block": (data[:-40], "chrSynthetic"),
                "partial-record": (bgzf(raw[:-5], directory), "chrSynthetic"),
                "reference-id-out-of-range": (patched(0, 0, "<i", 2), "chrSynthetic"),
                "mate-reference-out-of-range": (patched(0, 20, "<i", 7), "chrSynthetic"),
                "cigar-sequence-length-mismatch": (patched(0, 32 + items[0][8], "<I", (9 << 4) | 0), "chrSynthetic"),
                "record-too-short": (bgzf(join_records(header, [items[0][:20]]), directory), "chrSynthetic"),
                "negative-sequence-length": (patched(0, 16, "<i", -1), "chrSynthetic"),
                "not-bam-magic": (bgzf(b"BAM\x02" + raw[4:], directory), "chrSynthetic"),
            }
            for name, (payload, reference) in cases.items():
                with self.subTest(case=name):
                    native = run_native(payload, reference, 0, 1000)
                    self.assertNotEqual(native.returncode, 0)
                    self.assertEqual(native.stderr, b"")
                    # Never a complete-looking stream: nothing before admission,
                    # and no BGZF EOF block after a later failure.
                    if name in {"unknown-reference", "mislabeled-SAM", "empty-input", "not-bam-magic"}:
                        self.assertEqual(native.stdout, b"")
                    self.assertFalse(native.stdout.endswith(EOF_BLOCK))
                    self.assertNotEqual(run_pysam(payload, reference, 0, 1000).returncode, 0, name)

    def test_stricter_rejections_are_explicit(self):
        """Inputs HTSlib repairs or tolerates but RFC 0006 rejects (fail closed)."""
        with TemporaryDirectory() as directory:
            source = Path(directory) / "source.bam"
            write_fixture(source)
            raw = gzip.decompress(source.read_bytes())
            header, items = split_records(raw)
            first = bytearray(items[0])
            first[32 + first[8] - 1] = ord("x")  # unterminated read name
            copy = [bytes(first), *items[1:]]
            unterminated = bgzf(join_records(header, copy), directory)
            uncompressed = raw
            for name, payload in (("unterminated-read-name", unterminated),
                                  ("uncompressed-bam", uncompressed)):
                with self.subTest(case=name):
                    self.assertNotEqual(run_native(payload, "chrSynthetic", 0, 1000).returncode, 0)

    def test_invalid_arguments_fail_silently_before_reading_input(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / "source.bam"
            write_fixture(source)
            data = source.read_bytes()
            cases = {
                "too-few": ["chrSynthetic", "0"],
                "too-many": ["chrSynthetic", "0", "10", "1", "extra"],
                "non-numeric-start": ["chrSynthetic", "x", "10"],
                "negative-end": ["chrSynthetic", "0", "-1"],
                "empty-region": ["chrSynthetic", "10", "10"],
                "zero-threads": ["chrSynthetic", "0", "10", "0"],
                "too-many-threads": ["chrSynthetic", "0", "10", "9"],
                "non-utf8-reference": [b"chr\xff", "0", "10"],
            }
            for name, arguments in cases.items():
                with self.subTest(case=name):
                    result = subprocess.run([str(PACKAGED_FILTER), *arguments], input=data,
                                            capture_output=True, timeout=60, env={})
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual((result.stdout, result.stderr), (b"", b""))

    def assert_valid_output(self, data, directory):
        """One EOF block, last; readable by pysam and its bundled samtools."""
        blocks = frames(data)
        empty = [i for i, block in enumerate(blocks) if block[-4:] == b"\0\0\0\0"]
        self.assertEqual(empty, [len(blocks) - 1])
        self.assertEqual(blocks[-1], EOF_BLOCK)
        path = Path(directory) / "checked.bam"
        path.write_bytes(data)
        pysam.quickcheck(str(path))
        return int(pysam.view("-c", str(path)))

    def test_rfc0007_block_layouts_match_pysam(self):
        """Pass-through never changes decoded bytes, whatever the input block layout."""
        with TemporaryDirectory() as directory:
            source = Path(directory) / "layout.bam"
            generator = random.Random(20261220)
            # Unmapped records only in 1000..1100, so most aligned blocks are fully kept.
            alignments = [(f"r{i}", 4 if 1000 <= i < 1100 else generator.choice([0, 16, 256]),
                           "chrSynthetic", i * 5,
                           generator.choice(["100M", "40M5D60M", "10S90M", "30M3I67M"]),
                           "".join(generator.choices("ACGT", k=100))) for i in range(3000)]
            write_fixture(source, alignments)
            raw = gzip.decompress(source.read_bytes())
            header, items = split_records(raw)
            ends = record_ends(header, items)
            stale = [bytearray(r) for r in items]
            for record in stale[::7]:
                record[10] ^= 1  # bin no longer matches the alignment
            stale_raw = join_records(header, [bytes(r) for r in stale])
            aligned = ends[49::50]
            layouts = {
                "header-alone": (raw, [len(header), *aligned], 6),
                "header-shares-block": (raw, aligned, 1),
                "straddling": (raw, list(range(len(header) + 7, len(raw), 20011)), 6),
                "prefix-split": (raw, [len(header), *(e + 2 if i % 3 == 0 else e
                                                      for i, e in enumerate(aligned))], 9),
                "stale-bins": (stale_raw, [len(header), *aligned], 6),
            }
            for name, (stream, cuts, level) in layouts.items():
                data = bgzf_cut(stream, cuts, level)
                # Input blocks after the first and before the EOF block. Small
                # re-encoded blocks (such as a lone header) can equal their input.
                inputs = set(frames(data)[1:-1])
                for start, end in [(0, 20000), (3000, 9000), (7777, 7778), (16000, 17000)]:
                    for threads in (1, 4):
                        with self.subTest(layout=name, start=start, threads=threads):
                            native = run_native(data, "chrSynthetic", start, end, threads)
                            oracle = run_pysam(data, "chrSynthetic", start, end)
                            self.assertEqual((native.returncode, native.stderr), (0, b""))
                            self.assertEqual(oracle.returncode, 0)
                            self.assertEqual(gzip.decompress(native.stdout),
                                             gzip.decompress(oracle.stdout))
                            count = self.assert_valid_output(native.stdout, directory)
                            self.assertEqual(count, len(decoded(oracle.stdout, directory, "o.bam")[1]))
                            copied = sum(block in inputs for block in frames(native.stdout))
                            if name == "header-alone" and (start, end) == (0, 20000):
                                # 60 record blocks; the two holding unmapped records re-encode.
                                self.assertEqual(copied, 58)
                            if (start, end) == (16000, 17000):
                                self.assertEqual(count, 0)

    def test_rfc0007_late_failure_after_copied_blocks_is_not_published(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.bam"
            write_fixture(source, [(f"r{i}", 0, "chrSynthetic", i, "100M", "A" * 100)
                                   for i in range(2000)])
            raw = gzip.decompress(source.read_bytes())
            header, items = split_records(raw)
            data = bytearray(bgzf_cut(raw, [len(header), *record_ends(header, items)[99::100]]))
            body = len(data) - len(EOF_BLOCK)
            data[body - 8] ^= 1  # CRC32 of the last record block
            data = bytes(data)
            native = run_native(data, "chrSynthetic", 0, 5000)
            self.assertEqual((native.returncode, native.stderr), (1, b""))
            self.assertFalse(native.stdout.endswith(EOF_BLOCK))
            # Copied blocks reached stdout before the failure was found.
            self.assertIn(frames(data)[2], frames(native.stdout))
            with service(data) as (origin, _, _), client(origin) as c:
                target = root / "out.bam"
                report = analysis.filter_bam(c.open("s", "chrSynthetic", 0, 5000), target,
                                             "chrSynthetic", 0, 5000)
                self.assertEqual((report.state, report.error), ("Failed", "ConsumerFailed"))
                self.assertFalse(report.output_committed)
                self.assertFalse(target.exists())
                self.assertEqual(sorted(p.name for p in root.iterdir()), ["source.bam"])

    def test_rfc0007_isize_must_equal_the_inflated_length(self):
        """Review regression: a short inflate must never borrow stale or zero bytes."""
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.bam"
            write_fixture(source, [(f"r{i:02d}", 0, "chrSynthetic", i, "100M", "A" * 100)
                                   for i in range(11)])
            raw = gzip.decompress(source.read_bytes())
            header, items = split_records(raw)
            one = [struct.pack("<I", len(r)) + r for r in items]
            a, b = b"".join(one[:10]), one[10]
            self.assertEqual(len(a), 10 * len(b))
            prefix = bgzf_frame(header) + bgzf_frame(a)
            short = a[:-40]
            cases = {
                # Review proof of concept: CRC over the previous block's leftover bytes.
                "stale-previous-block": crafted_frame(b, zlib.crc32(b + a[len(b):]), len(a)),
                "zero-padding": crafted_frame(b, zlib.crc32(b + bytes(40)), len(b) + 40),
                # Review proof of concept: the block's last 40 bytes are missing.
                "truncated-block": crafted_frame(short, zlib.crc32(short + bytes(40)), len(a)),
                "isize-over-64k": crafted_frame(b, zlib.crc32(b), 65537),
                "isize-larger": crafted_frame(b, zlib.crc32(b), len(b) + 1),
                "isize-smaller": crafted_frame(b, zlib.crc32(b[:-1]), len(b) - 1),
            }
            for name, frame in cases.items():
                data = prefix + frame + EOF_BLOCK
                for threads in (1, 3):
                    with self.subTest(case=name, threads=threads):
                        native = run_native(data, "chrSynthetic", 0, 1000, threads)
                        self.assertEqual((native.returncode, native.stderr), (1, b""))
                        self.assertFalse(native.stdout.endswith(EOF_BLOCK))
                with self.subTest(case=name, path="filter_bam"), service(data) as (origin, _, _), \
                        client(origin) as c:
                    target = root / f"out-{name}.bam"
                    report = analysis.filter_bam(c.open("s", "chrSynthetic", 0, 1000), target,
                                                 "chrSynthetic", 0, 1000)
                    self.assertEqual((report.state, report.error), ("Failed", "ConsumerFailed"))
                    self.assertFalse(target.exists())
                    self.assertEqual(sorted(p.name for p in root.iterdir()), ["source.bam"])
            honest = prefix + crafted_frame(b, zlib.crc32(b), len(b)) + EOF_BLOCK
            native = run_native(honest, "chrSynthetic", 0, 1000)
            self.assertEqual((native.returncode, native.stderr), (0, b""))
            self.assertEqual(self.assert_valid_output(native.stdout, directory), 11)

    def test_missing_eof_marker_is_tolerated_like_htslib(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / "source.bam"
            write_fixture(source)
            data = source.read_bytes()
            eof = EOF_BLOCK
            self.assertTrue(data.endswith(eof))
            self.assertEqual(self.assert_parity(data[:-len(eof)], "chrSynthetic", 0, 1000, directory), "equal")


if __name__ == "__main__":
    unittest.main()
