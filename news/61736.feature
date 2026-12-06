OmegaConf.merge and Config.merge_with now accept an explicit type-aware list
deduplication mode (``list_merge="dedupe_by_type"`` or ``dedup=True``, also
available as ``OmegaConf.merge_deduplicated``). Merged lists are concatenated
in layer order and deduplicated by exact configuration value type and value,
so ``False`` and ``0`` stay distinct; the first occurrence and its node
(including interpolation references) are preserved. The default
``list_merge="override"`` behavior is unchanged.
