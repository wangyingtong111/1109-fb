Add ``dependency_cache=True`` to ``OmegaConf.register_resolver()``: cached
resolver results are kept per interpolation node and invalidated only when a
config node the resolver actually read changes, instead of keying purely on
literal argument text like ``use_cache``.
