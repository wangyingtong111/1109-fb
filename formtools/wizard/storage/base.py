from django.core.files.uploadedfile import UploadedFile
from django.utils.datastructures import MultiValueDict

from ..migrations import migrate_draft as migrate_draft_data
from .exceptions import NoFileStorageConfigured


class BaseStorage:
    step_key = 'step'
    step_data_key = 'step_data'
    step_files_key = 'step_files'
    extra_data_key = 'extra_data'
    version_key = 'version'
    version_aliases = ('draft_version', 'wizard_version')
    step_validation_versions_key = 'step_validation_versions'
    step_validation_versions_aliases = ('validation_versions', 'step_versions')
    invalid_steps_key = 'invalid_steps'

    def __init__(self, prefix, request=None, file_storage=None):
        self.prefix = 'wizard_%s' % prefix
        self.request = request
        self.file_storage = file_storage
        self._files = {}
        self._tmp_files = []

    def init_data(self):
        self.data = {
            self.step_key: None,
            self.step_data_key: {},
            self.step_files_key: {},
            self.extra_data_key: {},
        }

    def reset(self):
        # Store unused temporary file names in order to delete them
        # at the end of the response cycle through a callback attached in
        # `update_response`.
        wizard_files = self.data[self.step_files_key]
        for step_files in wizard_files.values():
            for step_file in step_files.values():
                self._tmp_files.append(step_file['tmp_name'])
        self.init_data()

    def get_draft_version(self):
        for key in (self.version_key, *self.version_aliases):
            if key in self.data:
                version = self.data[key]
                if version is not None:
                    return version
        return None

    def set_draft_version(self, version):
        self.data[self.version_key] = version
        for key in self.version_aliases:
            if key in self.data:
                self.data[key] = version

    def get_step_validation_versions(self):
        for key in (
            self.step_validation_versions_key,
            *self.step_validation_versions_aliases,
        ):
            if key in self.data:
                return self.data.get(key, {}) or {}
        return {}

    def set_step_validation_version(self, step, version):
        versions = dict(self.get_step_validation_versions())
        versions[step] = version
        self.data[self.step_validation_versions_key] = versions
        for key in self.step_validation_versions_aliases:
            if key in self.data:
                self.data[key] = versions

    def get_invalid_steps(self):
        return set(self.data.get(self.invalid_steps_key, ()) or ())

    def set_invalid_steps(self, steps):
        self.data[self.invalid_steps_key] = sorted(set(steps))

    def clear_invalid_step(self, step):
        invalid_steps = self.get_invalid_steps()
        invalid_steps.discard(step)
        self.set_invalid_steps(invalid_steps)

    def migrate_draft(self, from_version, to_version, rules, current_steps,
                      **kwargs):
        """Atomically migrate this storage's draft and return the result."""
        result = migrate_draft_data(
            self.data,
            from_version=from_version,
            to_version=to_version,
            rules=rules,
            current_steps=current_steps,
            step_key=self.step_key,
            step_data_key=self.step_data_key,
            step_files_key=self.step_files_key,
            version_key=self.version_key,
            step_validation_versions_key=self.step_validation_versions_key,
            invalid_steps_key=self.invalid_steps_key,
            **kwargs,
        )
        self.data = result.data
        self._files = {}
        return result

    migrate = migrate_draft

    def _get_current_step(self):
        return self.data[self.step_key]

    def _set_current_step(self, step):
        self.data[self.step_key] = step

    @property
    def current_step(self):
        return self._get_current_step()

    @current_step.setter
    def current_step(self, value):
        return self._set_current_step(value)

    def _get_extra_data(self):
        return self.data[self.extra_data_key]

    def _set_extra_data(self, extra_data):
        self.data[self.extra_data_key] = extra_data

    @property
    def extra_data(self):
        return self._get_extra_data()

    @extra_data.setter
    def extra_data(self, value):
        return self._set_extra_data(value)

    def get_step_data(self, step):
        # When reading the serialized data, upconvert it to a MultiValueDict,
        # some serializers (json) don't preserve the type of the object.
        values = self.data[self.step_data_key].get(step, None)
        if values is not None:
            values = MultiValueDict(values)
        return values

    def set_step_data(self, step, cleaned_data):
        # If the value is a MultiValueDict, convert it to a regular dict of the
        # underlying contents.  Some serializers call the public API on it (as
        # opposed to the underlying dict methods), in which case the content
        # can be truncated (__getitem__ returns only the first item).
        if isinstance(cleaned_data, MultiValueDict):
            cleaned_data = dict(cleaned_data.lists())
        self.data[self.step_data_key][step] = cleaned_data

    @property
    def current_step_data(self):
        return self.get_step_data(self.current_step)

    def get_step_files(self, step):
        wizard_files = self.data[self.step_files_key].get(step, {})

        if wizard_files and not self.file_storage:
            raise NoFileStorageConfigured(
                "You need to define 'file_storage' in your "
                "wizard view in order to handle file uploads.")

        files = {}
        for field, field_dict in wizard_files.items():
            field_dict = field_dict.copy()
            tmp_name = field_dict.pop('tmp_name')
            if (step, field) not in self._files:
                self._files[(step, field)] = UploadedFile(
                    file=self.file_storage.open(tmp_name), **field_dict)
            files[field] = self._files[(step, field)]
        return files or None

    def set_step_files(self, step, files):
        if files and not self.file_storage:
            raise NoFileStorageConfigured(
                "You need to define 'file_storage' in your "
                "wizard view in order to handle file uploads.")

        if step not in self.data[self.step_files_key]:
            self.data[self.step_files_key][step] = {}

        for field, field_file in (files or {}).items():
            tmp_filename = self.file_storage.save(field_file.name, field_file)
            file_dict = {
                'tmp_name': tmp_filename,
                'name': field_file.name,
                'content_type': field_file.content_type,
                'size': field_file.size,
                'charset': field_file.charset
            }
            self.data[self.step_files_key][step][field] = file_dict

    @property
    def current_step_files(self):
        return self.get_step_files(self.current_step)

    def update_response(self, response):
        def post_render_callback(response):
            for file in self._files.values():
                if not file.closed:
                    file.close()
            for tmp_file in self._tmp_files:
                self.file_storage.delete(tmp_file)

        if hasattr(response, 'render'):
            response.add_post_render_callback(post_render_callback)
        else:
            post_render_callback(response)
