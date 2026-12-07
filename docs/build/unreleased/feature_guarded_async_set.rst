.. change::
    :tags: feature, region

    Added :meth:`.CacheRegion.generation_token` and
    :meth:`.CacheRegion.set_if_current`, providing an invalidation-order
    guarded commit for deferred value generation such as
    ``async_creation_runner`` callbacks.  A background refresh captures the
    region generation when it starts and commits its result through
    :meth:`.CacheRegion.set_if_current`; if a hard
    :meth:`.CacheRegion.invalidate` superseded that generation while the
    refresh was running, the late value is discarded instead of overwriting
    a replacement value, the method returns ``False``, and the caller still
    releases its own dogpile lock.  Plain :meth:`.CacheRegion.set` continues
    to write unconditionally, and soft invalidation does not reject a
    refresh already in flight.
