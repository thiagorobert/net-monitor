"""Is the board's clock set? It has no battery, so after a start it is wrong until it has
heard the time from the internet."""
import ctypes
import os
import time

SYNCED = "/run/systemd/timesync/synchronized"       # made by systemd once the time is set


def _kernel_says_set():
    # adjtimex() with nothing to change only reports; 5 = "clock not set from outside".
    try:
        libc = ctypes.CDLL(None)
        return 0 <= libc.adjtimex(ctypes.create_string_buffer(1024)) < 5
    except (OSError, AttributeError):
        return False


def is_set():
    return os.path.exists(SYNCED) or _kernel_says_set()


def offset():
    """real time minus the running counter"""
    return time.time() - time.clock_gettime(time.CLOCK_BOOTTIME)
