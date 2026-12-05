Add an ``atomic`` option to ``OmegaConf.resolve``: when ``atomic=True``,
interpolations are resolved on a private working copy and the original config
(including existing node references and the resolver cache) is updated only if
the whole traversal succeeds, leaving the config untouched on failure.
