from collections.abc import Mapping
from dataclasses import dataclass, field


class DraftMigrationError(Exception):
    """Raised when a stored wizard draft cannot be migrated safely."""


class MissingStepMapping(DraftMigrationError):
    def __init__(self, step, message=None):
        self.step = step
        super().__init__(
            message or
            f"No migration mapping is configured for draft step {step!r}."
        )


class ConflictingStepMapping(DraftMigrationError):
    def __init__(self, step, targets):
        self.step = step
        self.targets = tuple(targets)
        super().__init__(
            f"Draft step {step!r} maps to more than one current step: "
            f"{', '.join(repr(target) for target in self.targets)}."
        )


class UnknownDraftVersion(DraftMigrationError):
    pass


# Descriptive aliases used by applications that prefer one convention or the
# other.
MigrationError = DraftMigrationError
MissingStepMappingError = MissingStepMapping
ConflictingStepMappingError = ConflictingStepMapping


_RULE_TARGET_KEYS = (
    'to', 'target', 'targets', 'new_name', 'new_names', 'new', 'name',
    'destination',
)
_RULE_FIELD_KEYS = (
    'fields', 'field_map', 'field_mapping', 'renamed_fields',
    'field_migrations',
)
_RULE_VALIDATION_KEYS = (
    'revalidate', 'validation_changed', 'validate', 'invalid',
    'needs_revalidation',
)
_RULE_VERSION_KEYS = (
    'validation_version', 'rule_version', 'validator_version', 'version',
)
_DROP_VALUES = (None, False, '', ())


@dataclass(frozen=True)
class StepMigration:
    source: str
    targets: tuple
    fields: Mapping = field(default_factory=dict)
    validation_changed: bool = False
    validation_version: object = None

    @property
    def drop(self):
        return not self.targets


@dataclass
class DraftMigrationResult:
    data: dict
    version: object
    current_step: object
    mappings: dict
    invalid_steps: set
    validation_versions: dict
    changed: bool = True

    @property
    def migrated_steps(self):
        return {
            source: migration.targets[0]
            for source, migration in self.mappings.items()
            if len(migration.targets) == 1
        }


def _targets(value, source):
    if isinstance(value, Mapping):
        for key in _RULE_TARGET_KEYS:
            if key in value:
                value = value[key]
                break
        else:
            if 'steps' in value and not isinstance(value['steps'], Mapping):
                value = value['steps']
            elif 'mapping' in value and isinstance(value['mapping'], str):
                value = value['mapping']
            else:
                value = source

    if value in _DROP_VALUES:
        return ()
    if isinstance(value, str):
        return (value,)
    if isinstance(value, (list, tuple)):
        return tuple(str(target) for target in value)
    return (str(value),)


def _normalize_rule(source, value):
    if callable(value):
        value = value(source)

    fields = {}
    validation_changed = False
    validation_version = None
    if isinstance(value, Mapping):
        for key in _RULE_FIELD_KEYS:
            mapping = value.get(key)
            if isinstance(mapping, Mapping):
                fields = dict(mapping)
                break
        validation_changed = any(
            bool(value.get(key)) for key in _RULE_VALIDATION_KEYS
        )
        for key in _RULE_VERSION_KEYS:
            if key in value:
                validation_version = value[key]
                break

    targets = _targets(value, source)
    if len(targets) > 1:
        raise ConflictingStepMapping(source, targets)
    return StepMigration(
        source=source,
        targets=targets,
        fields=fields,
        validation_changed=validation_changed,
        validation_version=validation_version,
    )


def _is_rule_spec(value):
    if isinstance(value, (str, list, tuple)) or value is None:
        return True
    if not isinstance(value, Mapping):
        return True
    option_keys = (
        _RULE_TARGET_KEYS + _RULE_FIELD_KEYS +
        _RULE_VALIDATION_KEYS + _RULE_VERSION_KEYS +
        ('steps', 'mapping')
    )
    return not value or any(key in value for key in option_keys)


def _ordered_version_layers(rules):
    layers = []
    if not isinstance(rules, Mapping):
        return layers
    for version, layer in rules.items():
        if version in (None, '*', 'legacy', 'steps'):
            continue
        if isinstance(layer, Mapping):
            layers.append((version, layer))
    try:
        return sorted(layers, key=lambda item: item[0])
    except TypeError:
        return layers


def _same_version(left, right):
    return left == right or str(left) == str(right)


def infer_legacy_version(rules):
    """Return the first source version declared in a migration map, if any."""
    if not isinstance(rules, Mapping):
        return None
    for key, value in rules.items():
        if key in (None, '*', 'legacy', 'steps', 'migrations', 'mapping'):
            continue
        if isinstance(value, Mapping) and not _is_rule_spec(value):
            return key
        if isinstance(key, (int, float)):
            return key
    return None


def _flatten_rule_layer(layer):
    flattened = dict(layer)
    for key in ('steps', 'migrations', 'mapping'):
        nested = flattened.get(key)
        if isinstance(nested, Mapping) and not _is_rule_spec(nested):
            flattened.update(nested)
            flattened.pop(key)
    for key in ('version', 'from_version', 'to_version'):
        flattened.pop(key, None)
    return flattened


def _classify_rule_entries(rules):
    global_rules = {}
    special_rules = {}
    version_entries = []
    for key, value in rules.items():
        if (
            key in ('steps', 'migrations', 'mapping') and
            isinstance(value, Mapping) and
            not _is_rule_spec(value)
        ):
            global_rules.update(value)
        elif key in ('version', 'from_version', 'to_version'):
            continue
        elif key in (None, '*', 'legacy') and isinstance(value, Mapping):
            special_rules.update(value)
        elif isinstance(value, Mapping) and not _is_rule_spec(value):
            version_entries.append((key, value))
        elif key not in (None, '*', 'legacy', 'steps'):
            global_rules[str(key)] = value
    return global_rules, special_rules, version_entries


def _select_rule_layers(global_rules, special_rules, version_entries,
                        from_version, to_version):
    layers = []
    if version_entries:
        version_entries = _ordered_version_layers(dict(version_entries))
        versions = [version for version, _ in version_entries]
        start = 0
        found = False
        for index, version in enumerate(versions):
            if _same_version(version, from_version):
                start = index
                found = True
                break

        selected_entries = version_entries[start:] if found else []
        for version, layer in selected_entries:
            if layers and _same_version(version, to_version):
                break
            combined = dict(global_rules)
            combined.update(special_rules)
            combined.update(layer)
            layers.append((version, combined))

        if not layers and global_rules:
            layers.append((from_version, global_rules))
    else:
        combined = dict(global_rules)
        combined.update(special_rules)
        layers = [(from_version, combined)]
    return layers


def _normalize_rule_layers(layers):
    normalized_layers = []
    for _, raw_layer in layers:
        layer = _flatten_rule_layer(raw_layer)
        normalized_layer = {}
        for source, value in layer.items():
            if source in (None, '*', 'legacy'):
                continue
            normalized_layer[str(source)] = _normalize_rule(
                str(source), value,
            )
        normalized_layers.append(normalized_layer)
    return normalized_layers


def _compose_rule_layers(normalized_layers):
    normalized = {}
    all_sources = {
        source
        for layer in normalized_layers
        for source in layer
    }
    for source in all_sources:
        current = source
        targets = (source,)
        fields = {}
        validation_changed = False
        validation_version = None
        migrated = False
        for layer in normalized_layers:
            migration = layer.get(current)
            if migration is None:
                continue
            migrated = True
            validation_changed = (
                validation_changed or migration.validation_changed
            )
            if migration.validation_version is not None:
                validation_version = migration.validation_version
            for old_field, new_field in migration.fields.items():
                for source_field, target_field in tuple(fields.items()):
                    if target_field == old_field:
                        fields[source_field] = new_field
                fields[old_field] = new_field
            if migration.drop:
                targets = ()
                current = None
                break
            targets = migration.targets
            current = migration.targets[0]
        if migrated:
            normalized[source] = StepMigration(
                source=source,
                targets=targets,
                fields=fields,
                validation_changed=validation_changed,
                validation_version=validation_version,
            )
    return normalized


def normalize_migrations(rules, from_version, to_version):
    """Normalize a migration declaration into ``source -> StepMigration``.

    Versioned declarations can contain a chain of migrations. Each layer is
    applied in order, which allows a draft to be upgraded through more than one
    application version.
    """
    if not rules:
        return {}
    if not isinstance(rules, Mapping):
        raise DraftMigrationError(
            "Draft migration rules must be a mapping."
        )

    entries = _classify_rule_entries(rules)
    layers = _select_rule_layers(*entries, from_version, to_version)
    if not layers:
        return {}
    return _compose_rule_layers(_normalize_rule_layers(layers))


def _rename_field(key, source, target, field_map):
    old_prefix = f'{source}-'
    new_prefix = f'{target}-'
    suffix = None
    if source != target and key.startswith(old_prefix):
        suffix = key[len(old_prefix):]
        key = f'{new_prefix}{suffix}'

    if suffix is None and source != target and key.startswith(new_prefix):
        suffix = key[len(new_prefix):]
    else:
        suffix = key if suffix is None else suffix

    for old_field, new_field in field_map.items():
        old_field = str(old_field)
        new_field = str(new_field)
        if suffix == old_field or key == old_field:
            if source != target or key.startswith(new_prefix):
                return f'{new_prefix}{new_field}'
            return new_field
    return key


def _merge_mapping(mapping, step_migrations, kind):
    if not isinstance(mapping, Mapping):
        return {}

    migrated = {}
    for source, value in mapping.items():
        migration = step_migrations.get(str(source))
        if migration is None:
            raise MissingStepMapping(source)
        if migration.drop:
            continue
        target = migration.targets[0]
        if target in migrated:
            raise ConflictingStepMapping(source, (target,))
        if kind == 'data':
            value = {
                _rename_field(
                    str(key), str(source), target, migration.fields,
                ): item
                for key, item in value.items()
            }
        elif kind == 'files':
            value = {
                _rename_field(
                    str(key), str(source), target, migration.fields,
                ): item
                for key, item in value.items()
            }
        migrated[target] = value
    return migrated


def _validation_versions_from_data(data, primary_key):
    for key in (primary_key, 'validation_versions', 'step_versions'):
        if key in data:
            return data.get(key, {}) or {}
    return {}


def _migrate_validation_versions(old_versions, step_migrations):
    migrated = {}
    for step, version in old_versions.items():
        migration = step_migrations.get(str(step))
        if migration and migration.drop:
            continue
        target = migration.targets[0] if migration else str(step)
        migrated[target] = version
    return migrated


def _map_steps(steps, step_migrations):
    mapped = set()
    for step in steps:
        migration = step_migrations.get(str(step))
        if migration and migration.drop:
            continue
        mapped.add(migration.targets[0] if migration else str(step))
    return mapped


def _mapping_validation_changes(
    step_migrations, old_versions, migrated_versions, old_defaults,
    current_versions, revalidate_steps,
):
    changed = set(revalidate_steps or ())
    for source, migration in step_migrations.items():
        if migration.drop:
            continue
        target = migration.targets[0]
        if migration.validation_changed:
            changed.add(target)

        old_version = migrated_versions.get(target)
        if old_version is None:
            old_version = old_versions.get(source)
        if old_version is None:
            old_version = old_defaults.get(target, old_defaults.get(source))
        new_version = current_versions.get(
            target, current_versions.get(source),
        )
        if migration.validation_version is not None:
            new_version = migration.validation_version
        if new_version is not None and old_version != new_version:
            changed.add(target)
    return changed


def _declared_validation_changes(
    referenced_steps, step_migrations, migrated_versions, old_defaults,
    current_versions,
):
    changed = set()
    for step, new_version in current_versions.items():
        if step not in referenced_steps:
            continue
        old_version = migrated_versions.get(step)
        if old_version is None:
            old_version = old_defaults.get(step)
        if old_version is None:
            for source, migration in step_migrations.items():
                if not migration.drop and migration.targets[0] == step:
                    old_version = old_defaults.get(source)
                    if old_version is not None:
                        break
        if old_version != new_version:
            changed.add(step)
    return changed


def _validate_step_mappings(referenced_steps, step_migrations, current_steps):
    for source in sorted(referenced_steps):
        migration = step_migrations.get(source)
        target = migration.targets[0] if migration and not migration.drop else None
        if migration is None and source not in current_steps:
            raise MissingStepMapping(source)
        if migration is not None and not migration.drop and target not in current_steps:
            raise MissingStepMapping(
                source,
                f"Draft step {source!r} maps to unknown current step "
                f"{target!r}.",
            )
        if migration and len(migration.targets) > 1:
            raise ConflictingStepMapping(source, migration.targets)


def migrate_draft(
    data,
    *,
    from_version,
    to_version,
    rules,
    current_steps,
    validation_versions=None,
    legacy_validation_versions=None,
    revalidate_steps=None,
    step_key='step',
    step_data_key='step_data',
    step_files_key='step_files',
    version_key='version',
    step_validation_versions_key='step_validation_versions',
    invalid_steps_key='invalid_steps',
):
    """Return migrated draft data without mutating ``data``.

    All mappings are resolved and checked before a result is returned. Callers
    can therefore simply leave the original storage untouched when this
    function raises :class:`DraftMigrationError`.
    """
    migrated_data = {
        key: dict(value) if isinstance(value, Mapping) else value
        for key, value in data.items()
    }
    if _same_version(from_version, to_version):
        validation_versions = _validation_versions_from_data(
            migrated_data, step_validation_versions_key,
        )
        invalid_steps = set(
            migrated_data.get(invalid_steps_key, ()) or ()
        )
        return DraftMigrationResult(
            data=migrated_data,
            version=to_version,
            current_step=migrated_data.get(step_key),
            mappings={},
            invalid_steps=invalid_steps,
            validation_versions=validation_versions,
            changed=False,
        )

    step_migrations = normalize_migrations(rules, from_version, to_version)
    current_steps = {str(step) for step in current_steps}
    if (
        isinstance(from_version, (int, float)) and
        isinstance(to_version, (int, float)) and
        from_version > to_version
    ):
        raise UnknownDraftVersion(
            f"Stored draft version {from_version!r} is newer than the "
            f"application's version {to_version!r}."
        )

    step_data = migrated_data.get(step_data_key, {}) or {}
    step_files = migrated_data.get(step_files_key, {}) or {}
    stored_current = migrated_data.get(step_key)

    referenced_steps = set(map(str, step_data)) | set(map(str, step_files))
    if stored_current is not None:
        referenced_steps.add(str(stored_current))

    for source in referenced_steps:
        if source not in step_migrations and source in current_steps:
            step_migrations[source] = StepMigration(
                source=source, targets=(source,),
            )

    # Validate the complete declaration before touching any part of the draft.
    _validate_step_mappings(
        referenced_steps, step_migrations, current_steps,
    )

    migrated_data[step_data_key] = _merge_mapping(
        step_data, step_migrations, 'data',
    )
    migrated_data[step_files_key] = _merge_mapping(
        step_files, step_migrations, 'files',
    )

    if stored_current is None:
        migrated_current = None
    else:
        migration = step_migrations.get(str(stored_current))
        migrated_current = (
            migration.targets[0] if migration and not migration.drop
            else str(stored_current)
        )
        if migration and migration.drop:
            migrated_current = None
    migrated_data[step_key] = migrated_current

    old_validation_versions = _validation_versions_from_data(
        migrated_data, step_validation_versions_key,
    )
    migrated_validation_versions = _migrate_validation_versions(
        old_validation_versions, step_migrations,
    )
    migrated_data[step_validation_versions_key] = migrated_validation_versions
    for alias in ('validation_versions', 'step_versions'):
        if alias in migrated_data:
            migrated_data[alias] = migrated_validation_versions

    invalid_steps = set(migrated_data.get(invalid_steps_key, ()) or ())
    mapped_invalid_steps = _map_steps(invalid_steps, step_migrations)

    current_validation_versions = dict(validation_versions or {})
    old_defaults = dict(legacy_validation_versions or {})
    changed_validation_steps = _mapping_validation_changes(
        step_migrations,
        old_validation_versions,
        migrated_validation_versions,
        old_defaults,
        current_validation_versions,
        revalidate_steps,
    )
    changed_validation_steps |= _declared_validation_changes(
        referenced_steps,
        step_migrations,
        migrated_validation_versions,
        old_defaults,
        current_validation_versions,
    )

    mapped_changed_steps = _map_steps(
        changed_validation_steps, step_migrations,
    )
    invalid_steps |= mapped_changed_steps
    migrated_data[invalid_steps_key] = sorted(invalid_steps)
    migrated_data[version_key] = to_version
    for alias in ('draft_version', 'wizard_version'):
        if alias in migrated_data:
            migrated_data[alias] = to_version

    return DraftMigrationResult(
        data=migrated_data,
        version=to_version,
        current_step=migrated_current,
        mappings=step_migrations,
        invalid_steps=invalid_steps,
        validation_versions=migrated_validation_versions,
    )
