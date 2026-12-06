---
title: Merge config sources
description: Combine defaults, environment settings, and overrides.
---

`OmegaConf.merge()` combines configs from left to right. Later values win
when the same key has a concrete value. Dictionaries merge recursively, while
a later list replaces an earlier list. The input configs are unchanged.

```python
>>> from omegaconf import OmegaConf
>>> defaults = OmegaConf.create({
...     "server": {
...         "host": "localhost",
...         "port": 80,
...     },
...     "users": ["a"],
... })
>>> override = OmegaConf.create({
...     "server": {
...         "port": 8080,
...     },
...     "users": ["b"],
... })
>>> environment = OmegaConf.create({
...     "server": {
...         "host": "service.internal",
...     },
... })
>>> merged = OmegaConf.merge(defaults, environment, override)
>>> OmegaConf.to_container(merged)
{'server': {'host': 'service.internal', 'port': 8080}, 'users': ['b']}
>>> defaults.server.port
80

```

## Type-aware list deduplication

Set `dedup=True` (or `list_merge="dedupe_by_type"`) to append overlay list
items instead of replacing the base list, keeping only the first occurrence of
each matching item. Matching uses the exact configuration value type as well as
the value, so `False` and `0` remain distinct.

```python
>>> base = OmegaConf.create({"choices": [False, "x", 0]})
>>> override = OmegaConf.create({"choices": [0, False, "x", 5]})
>>> merged = OmegaConf.merge(base, override, dedup=True)
>>> OmegaConf.to_container(merged)
{'choices': [False, 'x', 0, 5]}

```

The resulting items are still normal `ListConfig` nodes, including
interpolation references. Without this option, a later list still replaces an
earlier list.

## Missing values

A missing value (`???`) on the source side means “no value to apply,” so it
does not replace an existing concrete value. Merging in the opposite direction
fills the missing destination:

```python
>>> concrete = OmegaConf.create({
...     "server": {
...         "port": 80,
...     },
... })
>>> required = OmegaConf.create({
...     "server": {
...         "port": "???",
...     },
... })
>>> OmegaConf.merge(concrete, required).server.port
80
>>> OmegaConf.merge(required, concrete).server.port
80

```

This lets a schema declare a required field without erasing a value supplied
by another source. See [missing values](../concepts/missing-values) for how to
inspect a mandatory field.

## Dictionary union operators

For a `DictConfig`, `left | right` creates a merged config and leaves both
operands unchanged. `left |= right` merges into `left`. A plain dictionary can
appear on either side of `|`; these operators are not supported by
`ListConfig`.

```python
>>> base = OmegaConf.create({
...     "server": {
...         "host": "localhost",
...         "port": 80,
...     },
... })
>>> combined = base | {"server": {"port": 8080}, "debug": True}
>>> OmegaConf.to_container(combined)
{'server': {'host': 'localhost', 'port': 8080}, 'debug': True}
>>> base.server.port
80
>>> base |= {"server": {"host": "service.internal"}}
>>> OmegaConf.to_container(base)
{'server': {'host': 'service.internal', 'port': 80}}

```

## Faster destructive merging

`OmegaConf.unsafe_merge()` uses the same merge rules and can be faster, but it
consumes its input configs. Do not access those inputs after the call. Use
ordinary `merge()` unless this tradeoff matters:

```python
>>> base = OmegaConf.create({
...     "server": {
...         "host": "localhost",
...     },
... })
>>> override = OmegaConf.create({
...     "server": {
...         "port": 8080,
...     },
... })
>>> combined = OmegaConf.unsafe_merge(base, override)
>>> OmegaConf.to_container(combined)
{'server': {'host': 'localhost', 'port': 8080}}

```
