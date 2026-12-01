# Whole-group language selection (`Mobility::LocaleGroups`)

Per-field fallback reads let each attribute pick its own locale. Public archive
rules instead require that the **required** fields of a material all come from
the same language version. `Mobility::LocaleGroups` provides a data-layer entry
point that selects one locale for a whole group, while keeping optional fields
on explicit, separate policies and leaving the legacy per-locale accessors
untouched.

## Contracts

- `FieldContract` describes one field: whether it is required, its optional
  policy, and the predicate deciding whether a value counts as complete. The
  default predicate uses presence semantics, so an empty string is incomplete;
  a field can supply its own predicate (for example treating `""` as complete).
- `GroupContract` describes a related set of fields and the ordered locale
  preference. Required fields can be static or resolved at read time from the
  record type (pass a proc to `required:`).

## Selection

`Resolver#resolve` walks the locale preference order and adopts the **first**
locale in which every required field is complete.

- Required fields always come from the adopted locale.
- Optional fields never affect eligibility:
  - `:selected_locale` — value comes only from the adopted locale.
  - `:independent` — the value may fall back on its own through the preference
    order when the adopted locale has no value.

The returned `GroupSelection` carries the adopted locale, the data version,
every candidate with the first field at which an incomplete locale was skipped,
and each resolved field's value and source locale.

## Snapshots, versions and caching

Every read goes through an immutable `Snapshot` pinned to a data version.

- A write that lands after the snapshot is taken never changes the result, so
  reading a newer version does not alter an earlier retained result.
- `Service#issue` resolves several related groups from one snapshot, guaranteeing
  they are all judged from the same version; a later group cannot switch locale
  because a write completed mid-issuance.
- `SelectionCache` keys entries by record, contract fingerprint and version. A
  real update bumps the version, so a cached selection never crosses an update.

## Views

One selection produces two views, each with an `adoption` descriptor recording
the real method used:

- `FormalView` — the issued, whole-language values and their provenance.
- `EditView` — the same adopted result plus direct per-locale field access
  (`locale_field`, `field_by_locale`) for the legacy editor.

## Example

```ruby
store = Mobility::LocaleGroups::VersionedStore.new
store.create(:doc, type: :approval, values: {
  title:    { fr: "Projet", en: "Plan" },
  abstract: { fr: nil,       en: "Ready" }
})

contract = Mobility::LocaleGroups::GroupContract.new(
  :approval,
  field_options: {
    title: { required: true },
    abstract: { required: true },
    footer: { optional_policy: :independent }
  },
  locale_preference: %i[fr en]
)

service = Mobility::LocaleGroups::Service.new(source: store.for_record(:doc))
view = service.formal_view(contract)
view.selected_locale            #=> :en (fr skipped: abstract missing)
view.values                     #=> { title: "Plan", abstract: "Ready", ... }

edit = service.edit_view(contract)
edit.locale_field(:title, :fr)  #=> "Projet" (legacy per-locale read)
```

Use `Mobility::LocaleGroups::MobilitySource` to adapt a real Mobility model;
supply a version callable (e.g. a lock or timestamp column) to enable the
version-aware cache.
