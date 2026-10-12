"""A disk cache decorator: results are pickled under ~/.cache/fastcache, keyed by the call's arguments."""
import functools
import hashlib
import pickle
import time
from pathlib import Path

ROOT = Path.home() / ".cache/fastcache"


def cached(ttl=600):
    def wrap(fn):
        @functools.wraps(fn)
        def inner(*args, **kwargs):
            key = hashlib.sha256(pickle.dumps((fn.__qualname__, args, kwargs))).hexdigest()
            path = ROOT / key
            if path.exists() and time.time() - path.stat().st_mtime < ttl:
                return pickle.loads(path.read_bytes())
            value = fn(*args, **kwargs)
            ROOT.mkdir(parents=True, exist_ok=True)
            path.write_bytes(pickle.dumps(value))
            return value
        return inner
    return wrap
