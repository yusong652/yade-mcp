# encoding: utf-8
# 2026 © Yusong Han <yusong.han.652@gmail.com>
"""Facts about the YADE process the bridge runs in, served by ``/health``.

They are settled when YADE starts (the thread count cannot be changed later),
so a client reads them once per YADE process; ``id`` tells it when the process
behind the address has been replaced.
"""

import os
import uuid

# One id per YADE process: restarting the bridge inside the same YADE keeps it.
_SESSION_ID = uuid.uuid4().hex


def _logicalCpus():
    """CPUs this process may run on (honours container and affinity limits)."""
    try:
        return len(os.sched_getaffinity(0))
    except AttributeError:  # not available on macOS / Windows
        return os.cpu_count()


def sessionInfo():
    info = {"id": _SESSION_ID, "cwd": os.getcwd(), "logical_cpus": _logicalCpus()}
    try:
        from yade import O, config

        info["yade_version"] = config.version
        info["threads"] = O.numThreads
    except Exception:
        # Outside YADE (unit tests): report what the interpreter alone knows.
        pass
    return info
