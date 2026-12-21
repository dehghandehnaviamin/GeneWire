"""Private configuration and sanitized command-line access to the existing APIs."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from importlib import util
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import signal
import stat
import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .manifests import SourceManifest

from . import Cancellation, Client, Destination, GeneWireError
from .analysis import filter_bam
from .jobs import clean_bam_job, inspect_bam_job
from . import recovery as store

OPERATIONS = ("fetch", "recover", "inspect", "clean")
ERRORS = frozenset((
    "InvalidQuery", "InvalidState", "Unsupported", "TicketInvalid", "AccessDenied",
    "NetworkPolicy", "ResponseInvalid", "TransportFailed", "ResourceLimit",
    "DeadlineExceeded", "Cancelled", "ConsumerFailed", "InternalFailure",
    "CleanupTimeout", "CheckpointInvalid", "CheckpointMissing", "CheckpointMismatch",
    "RecoveryBusy", "StorageFailure", "IntegrityFailed", "DestinationExists",
))


class ConfigError(Exception):
    def __init__(self, field="schema"):
        self.field = field


class _Version(argparse.Action):
    """Resolve package metadata only when --version is requested (start-up cost)."""
    def __init__(self, option_strings, dest=argparse.SUPPRESS, default=argparse.SUPPRESS, help=None):
        super().__init__(option_strings, dest=dest, default=default, nargs=0, help=help)

    def __call__(self, parser, namespace, values, option_string=None):
        from importlib import metadata
        print(metadata.version("genewire"))
        parser.exit()


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse normally echoes untrusted argument values to stderr.
        raise ConfigError("arguments")


@dataclass(frozen=True)
class Job:
    service: str
    destinations: dict[str, Destination]
    object_id: str
    reference: str
    start: int
    end: int
    destination: Path
    workspace: Path
    expected_sha256: str | None
    max_source_bytes: int
    max_output_bytes: int
    timeout_s: int | float
    cleanup_timeout_s: int | float
    timeout_ms: int
    loopback_http_for_tests: bool
    control_token_env: str | None
    additional_ca_pem: bytes | None
    manifest: SourceManifest | None = None
    manifest_path: Path | None = None


def _read(path, limit, *, private):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_size > limit
                or info.st_mode & (0o077 if private else 0o022)
                or info.st_uid not in ((os.geteuid(),) if private else (0, os.geteuid()))
                or (private and info.st_nlink != 1)):
            raise ConfigError("configuration_file" if private else "additional_ca_file")
        with os.fdopen(fd, "rb") as file:
            fd = None
            data = file.read(limit + 1)
        if len(data) > limit:
            raise ConfigError("configuration_file" if private else "additional_ca_file")
        return data
    finally:
        if fd is not None:
            os.close(fd)


# The deepest valid configuration is 4 (object > destinations > policy >
# addresses). 32 leaves headroom below serde_json's 128. The bound is checked
# only after json.loads has parsed the whole document, so deeper input can
# raise RecursionError first (sooner on a small thread stack). load_job and
# load_plan catch RecursionError and report it as schema as well, so every
# outcome of over-deep input is the same InvalidConfig/schema.
CONFIG_JSON_DEPTH = 32


def _reject_constant(token):
    raise ValueError("non-finite")


def _finite_float(token):
    value = float(token)
    if value in (math.inf, -math.inf):
        raise ValueError("non-finite")
    return value


def _finite_int(token):
    value = int(token)
    try:
        float(value)
    except OverflowError:
        raise ValueError("non-finite") from None
    return value


def parse_config_json(data):
    """Shared RFC 0009 P2 grammar: RFC 8259 JSON in strict UTF-8 without a BOM,
    finite numbers, no lone surrogates, depth <= 32, no duplicate keys.
    Raises ValueError (or a subclass) on any violation."""
    if data.startswith(b"\xef\xbb\xbf"):
        raise ValueError("bom")
    # A strict UTF-8 decode also rejects UTF-16/32 and encoded surrogates.
    value = json.loads(data.decode("utf-8"), object_pairs_hook=store._unique_pairs,
                       parse_constant=_reject_constant, parse_float=_finite_float,
                       parse_int=_finite_int)
    pending = [(value, 1)]
    while pending:
        item, depth = pending.pop()
        if isinstance(item, str):
            item.encode("utf-8")  # a lone surrogate escape raises UnicodeEncodeError
        elif isinstance(item, (dict, list)):
            if depth > CONFIG_JSON_DEPTH:
                raise ValueError("depth")
            children = [*item.keys(), *item.values()] if isinstance(item, dict) else item
            pending.extend((child, depth + 1) for child in children)
    return value


def core_address(text):
    """True exactly when the core's `str::parse::<IpAddr>` accepts `text`
    (RFC 0009 P3). `ipaddress` agrees with Rust 1.93 except that it also takes
    IPv6 scope IDs (`fe80::1%en0`); non-ASCII is refused outright so no
    Unicode digit handling can widen the grammar."""
    if type(text) is not str or not text.isascii() or "%" in text:
        return False
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return False
    return True


def load_job(path, operation):
    """Read one bounded owner-controlled file; never echo its values on failure."""
    try:
        config_path = Path(path).absolute()
        parent = config_path.parent.resolve(strict=True)
        data = parse_config_json(_read(config_path, 65536, private=True))
        required = {"version", "service", "destinations", "object_id", "reference", "start", "end", "destination"}
        optional = {"workspace", "expected_sha256", "max_source_bytes", "max_output_bytes",
                    "timeout_s", "cleanup_timeout_s", "timeout_ms", "loopback_http_for_tests",
                    "control_token_env", "additional_ca_file", "source_manifest", "source_version"}
        if type(data) is not dict or not required <= data.keys() or data.keys() - required - optional:
            raise ConfigError()
        if type(data["version"]) is not int or data["version"] != 1:
            raise ConfigError("version")
        for field in ("service", "object_id", "reference", "destination"):
            if not store._valid_text(data[field]):
                raise ConfigError(field)
        if data["object_id"] in (".", "..") or data["reference"] == "*":
            raise ConfigError("query")
        if (any(type(data[f]) is not int or not 0 <= data[f] <= 2**32 - 1 for f in ("start", "end"))
                or data["start"] >= data["end"]):
            raise ConfigError("query")
        values = {"max_source_bytes": 1024**3, "max_output_bytes": 1024**3,
                  "timeout_s": 600, "cleanup_timeout_s": 5, "timeout_ms": 600000,
                  "loopback_http_for_tests": False, "control_token_env": None,
                  "additional_ca_pem": None}
        for field in ("max_source_bytes", "max_output_bytes", "timeout_ms"):
            value = data.get(field, values[field])
            maximum = 86400000 if field == "timeout_ms" else 2**63 - 1
            if type(value) is not int or not 0 < value <= maximum:
                raise ConfigError(field)
            values[field] = value
        for field in ("timeout_s", "cleanup_timeout_s"):
            value = data.get(field, values[field])
            if type(value) not in (int, float) or not 0 < value <= 86400:
                raise ConfigError(field)
            values[field] = value
        loopback = data.get("loopback_http_for_tests", False)
        if type(loopback) is not bool:
            raise ConfigError("loopback_http_for_tests")
        values["loopback_http_for_tests"] = loopback
        env = data.get("control_token_env")
        if env is not None and (not isinstance(env, str) or re.fullmatch(r"[A-Z_][A-Z0-9_]{0,127}", env) is None):
            raise ConfigError("control_token_env")
        values["control_token_env"] = env
        destinations = data["destinations"]
        if type(destinations) is not dict or not 1 <= len(destinations) <= 32:
            raise ConfigError("destinations")
        parsed = {}
        for origin, policy in destinations.items():
            if (not store._valid_text(origin) or type(policy) is not dict
                    or "addresses" not in policy or policy.keys() - {"addresses", "allow_ticket_authorization"}):
                raise ConfigError("destinations")
            addresses = policy["addresses"]
            allowed = policy.get("allow_ticket_authorization", False)
            if (type(addresses) is not list or not 1 <= len(addresses) <= 16
                    or any(type(a) is not str for a in addresses) or type(allowed) is not bool):
                raise ConfigError("destinations")
            if not all(core_address(address) for address in addresses):
                raise ConfigError()
            parsed[origin] = Destination(addresses, allowed)
        def local(value, field):
            if not store._valid_text(value):
                raise ConfigError(field)
            result = Path(value)
            return result if result.is_absolute() else parent / result
        target = local(data["destination"], "destination")
        workspace = local(data.get("workspace", str(target.with_name(target.name + ".job"))), "workspace")
        digest = data.get("expected_sha256")
        if 'source_manifest' in data:
            from .manifests import load_manifest
            if not store._valid_text(data.get('source_version')):
                raise ConfigError('source_version')
            manifest_path=local(data['source_manifest'],'source_manifest')
            manifest_path=manifest_path.parent.resolve(strict=True)/manifest_path.name
            try:
                manifest=load_manifest(manifest_path,expected_version=data['source_version'])
            except GeneWireError:
                raise ConfigError('source_manifest') from None
            if (manifest.query != (data['service'],data['object_id'],data['reference'],data['start'],data['end'])
                    or manifest.source_bytes > values['max_source_bytes']
                    or (digest is not None and digest != manifest.sha256)):
                raise ConfigError('source_manifest')
            digest=manifest.sha256
            values.update(manifest=manifest,manifest_path=manifest_path)
        elif 'source_version' in data:
            raise ConfigError('source_manifest')
        if (digest is not None and not store._digest(digest)) or (operation != "fetch" and digest is None):
            raise ConfigError("expected_sha256")
        if "additional_ca_file" in data:
            values["additional_ca_pem"] = _read(local(data["additional_ca_file"], "additional_ca_file"), 65536, private=False)
        return Job(data["service"], parsed, data["object_id"], data["reference"],
                   data["start"], data["end"], target, workspace, digest, **values)
    except ConfigError:
        raise
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
        raise ConfigError() from None


@contextmanager
def _signals(token):
    state = {"received": [], "cleanup_complete": True}
    previous = {}
    stopped = threading.Event()
    reader, writer = os.pipe()
    os.set_blocking(reader, False)
    os.set_blocking(writer, False)
    previous_fd = None
    def cancel(number, frame):
        # Python handlers can interrupt _commit while its non-reentrant lock is
        # held. Never acquire the token/native locks from a signal handler.
        if not state["received"]:
            state["received"].append(number)
    def dispatch():
        while not stopped.wait(.01):
            try:
                pending = os.read(reader, 4096)
            except BlockingIOError:
                continue
            for number in pending:
                if number in (signal.SIGINT, signal.SIGTERM):
                    if not state["received"]:
                        state["received"].append(number)
                    token.cancel()
                    return
    dispatcher = threading.Thread(target=dispatch, name="genewire-signal", daemon=True)
    try:
        for number in (signal.SIGINT, signal.SIGTERM):
            previous[number] = signal.signal(number, cancel)
        # The low-level handler writes even while the main thread is detached
        # inside a blocked native read; a Python-only handler cannot wake it.
        previous_fd = signal.set_wakeup_fd(writer, warn_on_full_buffer=False)
        dispatcher.start()
        yield state
    finally:
        if previous_fd is not None:
            signal.set_wakeup_fd(previous_fd)
        for number, handler in previous.items():
            signal.signal(number, handler)
        stopped.set()
        if dispatcher.ident is not None:
            dispatcher.join(timeout=1)
            state["cleanup_complete"] = not dispatcher.is_alive()
        os.close(reader)
        os.close(writer)


def _category(failure):
    category = str(failure)
    return category if category in ERRORS else "InternalFailure"


def _client_for(job):
    secret = None
    if job.control_token_env is not None:
        # Read the raw bytes: os.environ would surrogate-escape a non-UTF-8
        # value (or decode it with a non-UTF-8 locale codec). RFC 0009 P6.
        if os.supports_bytes_environ:
            raw = os.environb.get(job.control_token_env.encode())
        else:
            raw = os.environ.get(job.control_token_env)
            raw = None if raw is None else raw.encode("utf-8", "surrogatepass")
        if not raw or len(raw) > 65536:
            raise ConfigError("control_token_env")
        try:
            secret = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise ConfigError("control_token_env") from None
    factory=Client
    options={}
    if job.manifest is not None:
        from ._manifest_client import ManifestClient
        factory=ManifestClient
        options['manifest']=job.manifest
        options['cleanup_timeout_s']=job.cleanup_timeout_s
    else:
        options['service']=job.service
    return factory(destinations=job.destinations, **options, control_token=secret,
                    loopback_http_for_tests=job.loopback_http_for_tests,
                    timeout_ms=job.timeout_ms, result_bytes=job.max_source_bytes,
                    additional_ca_pem=job.additional_ca_pem)


def execute(operation, job, token):
    if operation=='fetch' and job.manifest is not None and job.manifest.profile=='ImmutableBamObject':
        return {'operation':operation,'ok':False,'error':'Unsupported'},1
    # Fetch runs only the packaged native decoder (RFC 0009 P1); recover keeps
    # its analysis-extra gate.
    if operation == "recover" and util.find_spec("pysam") is None:
        return {"operation": operation, "ok": False, "error": "MissingAnalysisDependency",
                "hint": "Install the analysis extra from the same GeneWire wheel."}, 3
    if operation == "fetch" and os.path.lexists(job.destination):
        return {"operation": operation, "ok": False, "error": "DestinationExists"}, 1
    client = _client_for(job)
    report = None
    close_error = None
    try:
        if operation == "fetch":
            stream = client.open(job.object_id, job.reference, job.start, job.end)
            report = filter_bam(stream, job.destination, job.reference, job.start, job.end,
                                timeout_s=job.timeout_s, cleanup_timeout_s=job.cleanup_timeout_s,
                                max_output_bytes=job.max_output_bytes, cancellation=token)
        else:
            options = dict(expected_sha256=job.expected_sha256,
                           max_source_bytes=job.max_source_bytes, max_output_bytes=job.max_output_bytes,
                           cancellation=token)
            if operation == "recover":
                options.update(timeout_s=job.timeout_s, cleanup_timeout_s=job.cleanup_timeout_s)
            function = {"recover": store.recover_bam, "inspect": inspect_bam_job, "clean": clean_bam_job}[operation]
            report = function(client, job.object_id, job.reference, job.start, job.end,
                              job.destination, job.workspace, **options)
    finally:
        try:
            client.close()
        except GeneWireError as failure:
            close_error = _category(failure)
    ok = report.error is None and close_error is None
    result = {"operation": operation, "ok": ok, "report": asdict(report)}
    if close_error:
        result["client_cleanup_error"] = close_error
    return result, 0 if ok else 1


def main(argv=None):
    parser = Parser(prog="genewire", description="Retrieve and filter one BAM region; inspect or recover an owned job.")
    parser.add_argument("--version", action=_Version, help="show program's version number and exit")
    commands = parser.add_subparsers(dest="operation", required=True, parser_class=Parser)
    for name in OPERATIONS:
        command = commands.add_parser(name, help={"fetch": "Stream a filtered BAM to a new destination",
                    "recover": "Run or recover a SHA-256-pinned BAM job", "inspect": "Verify an existing job without writes/network",
                    "clean": "Release owned artifacts while preserving accepted output"}[name])
        command.add_argument("--config", required=True, help="Private mode-0600 version-1 JSON job file")
    demo = commands.add_parser("demo", help="Run a generated synthetic example over loopback only")
    demo.add_argument("--directory", required=True, help="New private directory for generated example files")
    batch_demo = commands.add_parser("batch-demo", help="Run a synthetic independent-job analysis workflow")
    batch_demo.add_argument("--directory", required=True, help="New private example directory")
    resume_demo = commands.add_parser('resume-demo', help='Run a synthetic verified-prefix recovery example')
    resume_demo.add_argument('--directory',required=True,help='New private example directory')
    batch = commands.add_parser("batch", help="Run bounded independent recoverable BAM jobs")
    batch.add_argument("--plan", required=True, help="Private version-1 JSON batch plan")
    manifest = commands.add_parser('manifest', help='Produce a private manifest from an externally trusted local BAM source')
    for argument in ('config','source','descriptor','output'):
        manifest.add_argument('--'+argument, required=True)
    operation = "arguments"
    try:
        args = parser.parse_args(argv)
        operation = args.operation
        if operation=='resume-demo':
            from ._resume_demo import run_resume_demo
            result,code=run_resume_demo(Path(args.directory))
        elif operation in ("demo", "batch-demo"):
            from ._demo import run_demo
            result, code = run_demo(Path(args.directory), batch=operation == "batch-demo")
        else:
            if operation == "batch":
                from .batch import load_plan, run_batch
                job = load_plan(args.plan)
            else:
                job = load_job(args.config, 'fetch' if operation == 'manifest' else operation)
            token = Cancellation()
            with _signals(token) as signals:
                if operation == 'manifest':
                    from .manifests import private_json, produce_manifest
                    client=_client_for(job)
                    client.close()
                    report=produce_manifest(args.source,args.output,service=job.service,
                        object_id=job.object_id,reference=job.reference,start=job.start,end=job.end,
                        descriptor=private_json(args.descriptor,16384),max_source_bytes=job.max_source_bytes,
                        expected_sha256=job.expected_sha256,cancellation=token)
                    result={'operation':'manifest','ok':report['error'] is None,'report':report}
                    code=0 if result['ok'] else 1
                else:
                    result, code = run_batch(job, cancellation=token) if operation == "batch" else execute(operation, job, token)
                if result.get("report", {}).get("error") == "Cancelled":
                    code = 128 + (signals["received"][0] if signals["received"] else signal.SIGINT)
            result["signal_cleanup_complete"] = signals["cleanup_complete"]
            if not signals["cleanup_complete"]:
                result["ok"], code = False, 1
    except ConfigError as failure:
        result, code = {"operation": operation, "ok": False, "error": "InvalidConfig", "field": failure.field}, 2
    except GeneWireError as failure:
        result, code = {"operation": operation, "ok": False, "error": _category(failure)}, 1
    except OSError:
        result, code = {"operation": operation, "ok": False, "error": "StorageFailure"}, 1
    except KeyboardInterrupt:
        result, code = {"operation": operation, "ok": False, "error": "Cancelled"}, 130
    except Exception:
        result, code = {"operation": operation, "ok": False, "error": "InternalFailure"}, 1
    print(json.dumps(result, sort_keys=True))
    return code
