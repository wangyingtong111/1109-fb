.. change::
    :tags: usecase

    :meth:`.CacheRegion.get_or_create_multi` (and therefore the
    :meth:`.CacheRegion.cache_multi_on_arguments` decorator) now supports
    definite partial results from the creation function.  A position in the
    returned sequence may hold the :data:`.api.NO_VALUE` token to indicate
    that no value could be generated for the corresponding key on this round.
    Such positions are not written to the cache and are returned as
    :data:`.api.NO_VALUE`, keeping them distinct from a legitimately
    generated value such as ``None``; the missing keys are then simply
    regenerated on the next call.  Duplicate keys in the input continue to
    resolve to a single generated value at every position.  Additionally, a
    creation function that returns a sequence whose length does not match the
    number of requested keys now raises :class:`.exception.ValidationError`
    before any value is written to the cache, rather than silently dropping
    the extra keys.
