"""Protocol v3 component-study harness: bindings, output accounting and labels."""
import json
from pathlib import Path
import shutil
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from check_native_filter import (INHERITED, METRICS, ROOT, bgzf_blocks, build_launcher, check_inherited,
                                 diagnose, effect, packaged_native, trial)

EOF_BLOCK = bytes.fromhex('1f8b08040000000000ff0600424302001b0003000000000000000000')


def frame(payload):
    deflate = zlib.compressobj(6, zlib.DEFLATED, -15)
    data = deflate.compress(payload) + deflate.flush()
    return (b'\x1f\x8b\x08\x04\x00\x00\x00\x00\x00\xff\x06\x00BC\x02\x00'
            + struct.pack('<H', 18 + len(data) + 8 - 1) + data
            + struct.pack('<II', zlib.crc32(payload), len(payload)))


def ratio(**medians):
    return {metric: dict(median=medians.get(metric, 0.5)) for metric in METRICS}


class BindingTests(unittest.TestCase):
    def test_inherited_documents_match_their_declared_digests(self):
        self.assertEqual(check_inherited(), INHERITED)
        v3 = (ROOT / 'docs/benchmarks/bam-native-filter-v3.md').read_text()
        for digest in INHERITED.values():
            self.assertIn(digest, v3)

    def test_an_edited_inherited_document_stops_the_run(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name in INHERITED:
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, root / name)
            check_inherited(root)
            name = next(iter(INHERITED))
            (root / name).write_text((root / name).read_text() + '\n')
            with self.assertRaisesRegex(ValueError, 'inherited protocol digest mismatch'):
                check_inherited(root)

    def test_measured_native_must_be_the_packaged_source_build(self):
        from genewire import analysis
        packaged = Path(analysis._decoder_path())
        path, digest = packaged_native(packaged)
        self.assertEqual(path, packaged)
        self.assertEqual(len(digest), 64)
        with TemporaryDirectory() as directory:
            other = Path(directory) / 'genewire-bam-filter'
            other.write_bytes(packaged.read_bytes() + b'\0')
            with self.assertRaisesRegex(ValueError, 'differs from the source build'):
                packaged_native(other)


class BlockAccountingTests(unittest.TestCase):
    def test_block_sizes_include_empty_eof(self):
        data = frame(b'a' * 100) + frame(b'b' * 7) + EOF_BLOCK
        self.assertEqual(bgzf_blocks(data), [100, 7, 0])
        self.assertEqual(bgzf_blocks(b''), [])

    def test_malformed_framing_is_rejected(self):
        data = frame(b'a' * 100) + EOF_BLOCK
        for bad in (data[:-1], data[:10], b'\x1f\x8b\x08\x00' + data[4:], data + b'\0'):
            with self.subTest(size=len(bad)), self.assertRaisesRegex(ValueError, 'malformed BGZF'):
                bgzf_blocks(bad)


class DiagnosticTests(unittest.TestCase):
    STATS = dict(copied_blocks=1, copied_bytes=100, input_blocks=4, input_empty_blocks=1,
                 eligible_blocks=1, lost_to_header=1, lost_to_edges=0, lost_to_rejection=1,
                 lost_to_bin=0)

    def fake_stages(self, directory, output, exit_status=0):
        """A stand-in for genewire-bam-stages that writes fixed BAM bytes and counts."""
        (directory / 'out.bin').write_bytes(output)
        script = directory / 'stages'
        script.write_text(
            f'#!{sys.executable}\nimport sys\n'
            f'sys.stdout.buffer.write(open({str(directory / "out.bin")!r}, "rb").read())\n'
            f'sys.stderr.write({json.dumps(self.STATS)!r})\nsys.exit({exit_status})\n')
        script.chmod(0o755)
        return script

    def test_shares_come_from_the_product_output_blocks(self):
        product = frame(b'h' * 20) + frame(b'r' * 100) + frame(b's' * 30) + EOF_BLOCK
        with TemporaryDirectory() as directory:
            base = Path(directory)
            (base / 'product.bam').write_bytes(product)
            result = diagnose(self.fake_stages(base, product), base / 'source.bam', 0, 10, 4,
                              base / 'product.bam')
        self.assertEqual(result['threads'], 4)
        self.assertEqual((result['output_data_blocks'], result['output_empty_blocks']), (3, 1))
        self.assertEqual(result['output_payload_bytes'], 150)
        self.assertEqual(result['output_bytes'], len(product))
        self.assertAlmostEqual(result['copied_block_share'], 1 / 3)
        self.assertAlmostEqual(result['copied_payload_share'], 100 / 150)
        self.assertEqual(result['lost'], dict(header=1, edges=0, rejection=1, bin=0))

    def test_diagnostic_must_reproduce_the_product_output(self):
        product = frame(b'r' * 100) + EOF_BLOCK
        with TemporaryDirectory() as directory:
            base = Path(directory)
            (base / 'product.bam').write_bytes(product)
            with self.assertRaisesRegex(RuntimeError, 'differs from the product output'):
                diagnose(self.fake_stages(base, frame(b'x' * 100) + EOF_BLOCK), base / 's.bam', 0, 10, 1,
                         base / 'product.bam')
            with self.assertRaisesRegex(RuntimeError, 'stage diagnostic failed'):
                diagnose(self.fake_stages(base, product, exit_status=1), base / 's.bam', 0, 10, 1,
                         base / 'product.bam')


class EffectTests(unittest.TestCase):
    def test_pysam_comparison_keeps_the_20_percent_rule(self):
        self.assertEqual(effect('native_1/pysam_worker', ratio(elapsed_s=0.80), True)['elapsed_label'],
                         'benefit')
        self.assertEqual(effect('native_1/pysam_worker', ratio(elapsed_s=0.81), True)['elapsed_label'],
                         'none')

    def test_samtools_comparison_has_c1_benefit_parity_and_cost_labels(self):
        labels = [effect('native_4/samtools_4', ratio(elapsed_s=value), True)['elapsed_label']
                  for value in (0.80, 0.81, 1.24, 1.25)]
        self.assertEqual(labels, ['benefit', 'parity', 'parity', 'cost'])

    def test_every_losing_metric_is_reported_and_rss_respects_the_floor(self):
        losing = ratio(elapsed_s=1.01, cpu_s=0.9, max_rss_bytes=1.5, output_bytes=1.1)
        self.assertEqual(effect('native_1/samtools_1', losing, True),
                         dict(elapsed_label='parity', losses=['elapsed_s', 'max_rss_bytes', 'output_bytes'],
                              rss='comparable'))
        self.assertEqual(effect('native_1/samtools_1', losing, False)['losses'], ['elapsed_s', 'output_bytes'])
        self.assertEqual(effect('native_1/samtools_1', losing, False)['rss'], 'floor-bound')


@unittest.skipUnless(shutil.which('cc'), 'the launcher needs a C compiler')
class LauncherTrialTests(unittest.TestCase):
    def test_trial_records_the_bytes_written(self):
        with TemporaryDirectory() as directory:
            base = Path(directory)
            launcher, info = build_launcher(base)
            source = base / 'input.bin'
            source.write_bytes(b'x' * 12345)
            result = trial(launcher, ['/bin/cat'], source, base / 'output.bin')
        self.assertEqual((result['exit'], result['stderr_bytes'], result['output_bytes']), (0, 0, 12345))
        self.assertEqual(len(info['binary_sha256']), 64)


if __name__ == '__main__':
    unittest.main()
