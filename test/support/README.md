# Local test support

This directory exists only so the suite can run in a sandbox where the gems
declared in the gemspec/Gemfile (`mocha`, `test_declarative`) are not
installed and network access is unavailable. It is not part of the gem and is
not referenced by `lib/`.

* `test_helper.rb` — drop-in replacement loaded ahead of the real
  `test/test_helper.rb`; it skips `bundler/setup` and loads the local stubs.
* `local_stubs/test_declarative.rb` — provides the `test "name"` DSL.
* `local_stubs/mocha/minitest.rb` — minimal emulation of the subset of the
  mocha API the suite uses (`expects`/`stubs`/`returns`/`raises`/...).
* `run_suite.rb` — fixed-seed full-suite runner.

## Running

Single file (most reliable):

```sh
ruby -Itest/support -Ilib -Itest test/backend/source_test.rb
```

Full suite:

```sh
ruby -Itest/support -Ilib -Itest test/support/run_suite.rb
```

## Known limitation

The mocha emulation installs stubs as singleton methods and removes them on
teardown. It does not restore a pre-existing module singleton method that was
stubbed directly (the real mocha saves and restores it). The only such case in
this suite is `I18n::Backend::Transliterator.get` stubbed from
`test/i18n_test.rb`; when the full suite runs in an order where that test
precedes `test/backend/transliterator_test.rb`, the transliterator tests can
error. Running `test/backend/transliterator_test.rb` standalone is green, and
the official suite with the real `mocha` gem is unaffected. All other tests,
including the translation-source tests in `test/backend/source_test.rb`, run
green both standalone and in the full suite.
