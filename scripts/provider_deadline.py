"""Bound one provider call in a spawned process, without transferring raw errors."""
from contextlib import redirect_stderr, redirect_stdout
import json
import math
import multiprocessing
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

MAX_RESULT_BYTES = 8 * 1024 * 1024


class ProviderTimeout(TimeoutError):
    """An adapter exceeded its execution deadline or reported a timeout."""


class ProviderCleanupError(RuntimeError):
    """Do not continue a batch if a stalled worker could not be reaped."""


def _worker(output, provider, args, kwargs):
    with open(os.devnull, "w", encoding="utf-8") as sink, redirect_stdout(sink), redirect_stderr(sink):
        try:
            value = provider(*args, **kwargs)
            payload = json.dumps(["ok", value], allow_nan=False).encode("utf-8")
            if len(payload) > MAX_RESULT_BYTES:
                payload = b'["failed",null]'
        except TimeoutError:
            payload = b'["timeout",null]'
        except ImportError:
            payload = b'["dependency",null]'
        except ValueError:
            payload = b'["validation",null]'
        except Exception:
            payload = b'["failed",null]'
        Path(output).write_bytes(payload)


def call_provider(provider, timeout, *args, **kwargs):
    """Run a module-level adapter; time includes child startup and serialization."""
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("provider timeout must be positive and finite")
    with TemporaryDirectory(prefix="research-provider-") as folder:
        output = Path(folder) / "result.json"
        child = multiprocessing.get_context("spawn").Process(
            target=_worker, args=(str(output), provider, args, kwargs), daemon=True)
        deadline = monotonic() + timeout
        try:
            child.start()
            child.join(max(0, deadline - monotonic()))
            if child.is_alive():
                raise ProviderTimeout("provider time limit exceeded")
            if child.exitcode != 0 or not output.is_file() or output.stat().st_size > MAX_RESULT_BYTES:
                raise RuntimeError("provider did not complete")
            status, value = json.loads(output.read_bytes())
        finally:
            if child.pid is not None and child.is_alive():
                child.terminate()
                child.join(0.5)
                if child.is_alive():
                    child.kill()
                    child.join(1)
                if child.is_alive():
                    raise ProviderCleanupError("provider process did not stop")
            child.close()
    if status == "ok":
        return value
    if status == "timeout":
        raise ProviderTimeout("provider reported a timeout")
    if status == "dependency":
        raise ImportError("provider dependency unavailable")
    if status == "validation":
        raise ValueError("provider response invalid")
    raise RuntimeError("provider call failed")
