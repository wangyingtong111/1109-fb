# locvalue fixtures

These ELF objects back the `locvalue` unit tests. They are checked in so the
tests run without a compiler. Rebuild them with:

```sh
sh test/locvalue_fixtures/build_fixtures.sh
```

The C sources are small optimized functions where a composite local is split
across registers and the stack, and where a later program point leaves one
member with no location (an empty `DW_OP_piece`). The JSON files are example
stop snapshots consumed by `scripts/locvalue_demo.py`.
