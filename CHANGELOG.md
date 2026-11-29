### Unreleased

* `#discard` / `#undiscard` now persist only the discard column and the
  record's update timestamp, instead of saving every dirty attribute, so
  in-memory preview edits are no longer written to the database.
* The discard column is now set in memory before the `discard` callbacks run,
  so `discarded?` reflects the new state inside `before_discard`/`after_discard`.
  `undiscard` keeps flipping the column between its `before_` and `after_`
  callbacks.
* When a `before_discard` / `before_undiscard` callback throws `:abort`, the
  in-memory change to the discard column is now rolled back along with the
  database write, while unrelated in-memory changes are preserved.
* Regular save/update callbacks and validations are no longer triggered by
  `#discard` / `#undiscard`; the discard/undiscard callbacks still run.

### Version 2.0.0
Release date: 2026-05-27

* Require ActiveRecord >= 7.0; drop support for Rails 6.x and earlier
* Wrap `#discard` / `#undiscard` in a transaction so callback exceptions roll back the DB write (#84, #77)

### Version 1.4.0
Release date: 2024-11-05

* Support Rails 8.0 and 8.1 (#110, #111)

* More descriptive error messages (#108)

### Version 1.3.0
Release date: 2023-08-17

* Fix `undiscard` so it returns false instead of nil when the record isn't
  discarded (#95, #96)

### Version 1.2.1
Release date: 2021-12-16

* Support for ActiveRecord 7

### Version 1.2.0
Release date: 2020-02-17

* Add `discard_all!` and `undiscard_all!`
* Add `undiscarded?` and `kept?` to match the scopes of the same names

### Version 1.1.0
Release date: 2019-05-03

* Support for ActiveRecord 6
* `discard_all` and `undiscard_all` now return affected records
* Add `discard!` and `undiscard!`

### Version 1.0.0
Release date: 2018-03-16

* Add undiscard callbacks and `.undiscard_all`

### Version 0.2.0
Release date: 2017-11-22

* Add `.discard_all`
* Add `undiscarded` scope
* Add callbacks

### Version 0.1.0
Release date: 2017-04-28

* Initial version!
