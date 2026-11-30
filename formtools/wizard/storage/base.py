import contextlib

from django.core.files.uploadedfile import UploadedFile
from django.utils.datastructures import MultiValueDict

from .exceptions import NoFileStorageConfigured


_UNSET = object()


class BaseStorage:
    step_key = 'step'
    step_data_key = 'step_data'
    step_files_key = 'step_files'
    extra_data_key = 'extra_data'

    def __init__(self, prefix, request=None, file_storage=None):
        self.prefix = 'wizard_%s' % prefix
        self.request = request
        self.file_storage = file_storage
        self._files = {}
        self._retired_files = []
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

    @property
    def pending_cleanup(self):
        """
        Temporary files that still have to be removed when the response is
        finished.
        """
        return list(self._tmp_files)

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
        data = dict(self.data)
        step_data = dict(data.get(self.step_data_key, {}))
        step_data[step] = cleaned_data
        data[self.step_data_key] = step_data
        self.data = data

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

    def _committed_tmp_names(self):
        names = set()
        for step_files in self.data.get(self.step_files_key, {}).values():
            for step_file in step_files.values():
                names.add(step_file['tmp_name'])
        return names

    def _discard_staged_files(self, tmp_names, protected_names=()):
        protected_names = set(protected_names)
        for tmp_name in tmp_names:
            if tmp_name in protected_names:
                continue
            try:
                self.file_storage.delete(tmp_name)
            except Exception:
                # Keep a verifiable cleanup task when the backend refuses to
                # delete the file immediately.
                self._tmp_files.append(tmp_name)

    def _stage_step_files(self, files):
        if not files:
            return {}
        if not self.file_storage:
            raise NoFileStorageConfigured(
                "You need to define 'file_storage' in your "
                "wizard view in order to handle file uploads.")

        protected_names = self._committed_tmp_names()
        staged = {}
        saved_names = []
        try:
            for field, field_file in files.items():
                tmp_filename = self.file_storage.save(
                    field_file.name, field_file)
                saved_names.append(tmp_filename)
                staged[field] = {
                    'tmp_name': tmp_filename,
                    'name': field_file.name,
                    'content_type': field_file.content_type,
                    'size': field_file.size,
                    'charset': field_file.charset
                }
        except Exception:
            self._discard_staged_files(saved_names, protected_names)
            raise
        return staged

    def _retire_opened_files(self, step, fields):
        for field in fields:
            opened_file = self._files.pop((step, field), None)
            if opened_file is not None:
                # The old file handle may still be used by the response that
                # is currently being rendered. It is closed by
                # `update_response` like any other opened wizard file.
                self._retired_files.append(opened_file)

    def commit_step(self, step, step_data=_UNSET, files=_UNSET):
        """
        Store a step's data and uploaded files as one unit.

        Files are written first. Only when every file has been written is the
        storage data replaced in a single assignment. If a write or the data
        assignment fails, files written by this attempt are removed (or queued
        for removal) and the previously committed step is left untouched.
        """
        previous_data = self.data
        if files is _UNSET:
            staged = _UNSET
        else:
            staged = self._stage_step_files(files)

        try:
            data = dict(previous_data)

            if step_data is not _UNSET:
                if isinstance(step_data, MultiValueDict):
                    step_data = dict(step_data.lists())
                step_data_by_step = dict(data.get(self.step_data_key, {}))
                step_data_by_step[step] = step_data
                data[self.step_data_key] = step_data_by_step

            replaced_names = []
            if staged is not _UNSET:
                files_by_step = dict(data.get(self.step_files_key, {}))
                current_files = dict(files_by_step.get(step, {}))
                new_names = {file_dict['tmp_name']
                             for file_dict in staged.values()}
                for field in staged:
                    if field in current_files:
                        old_name = current_files[field]['tmp_name']
                        if old_name not in new_names:
                            replaced_names.append(old_name)
                current_files.update(staged)
                files_by_step[step] = current_files
                data[self.step_files_key] = files_by_step

            self.data = data
        except Exception:
            # A custom setter may fail after it has already changed the
            # backing store. Restore the snapshot before discarding blobs.
            try:
                current_data = self.data
            except Exception:
                current_data = None
            if current_data is not previous_data:
                with contextlib.suppress(Exception):
                    self.data = previous_data

            if staged is not _UNSET:
                new_names = [file_dict['tmp_name']
                             for file_dict in staged.values()]
                try:
                    still_committed = self._committed_tmp_names()
                except Exception:
                    still_committed = set()
                self._discard_staged_files(
                    [name for name in new_names if name not in still_committed],
                    still_committed,
                )
            raise

        if staged is not _UNSET:
            self._tmp_files.extend(replaced_names)
            self._retire_opened_files(step, staged.keys())

    def set_step_files(self, step, files):
        self.commit_step(step, files=files)

    @property
    def current_step_files(self):
        return self.get_step_files(self.current_step)

    def update_response(self, response):
        def post_render_callback(response):
            for file in self._files.values():
                if not file.closed:
                    file.close()
            for file in self._retired_files:
                if not file.closed:
                    file.close()
            for tmp_file in self._tmp_files:
                self.file_storage.delete(tmp_file)

        if hasattr(response, 'render'):
            response.add_post_render_callback(post_render_callback)
        else:
            post_render_callback(response)
