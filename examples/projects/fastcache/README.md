# fastcache

A tiny disk cache decorator for slow functions.

    pip install .

    from fastcache import cached

    @cached(ttl=600)
    def expensive(x): ...
