"""Process-wide Python audit guard for the benchmark, in addition to OS isolation."""

import sys

_enabled = False
_attempts = 0


def _guard(event, args):
    global _attempts
    if event.startswith(
        ("socket.", "subprocess.", "os.exec", "os.spawn", "os.posix_spawn", "os.system")
    ):
        _attempts += 1
        raise PermissionError("offline benchmark")


def install():
    global _enabled
    if not _enabled:
        sys.addaudithook(_guard)
        _enabled = True


def attempts():
    return _attempts
