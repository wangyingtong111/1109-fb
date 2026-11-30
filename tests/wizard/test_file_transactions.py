import os
import shutil
import uuid

from django.core.files.storage import FileSystemStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import HttpRequest, HttpResponse
from django.test import TestCase

from formtools.wizard.storage.cookie import CookieStorage
from formtools.wizard.storage.session import SessionStorage

from .storage import get_request


class StorageWriteError(Exception):
    pass


class MetadataWriteError(Exception):
    pass


def uploaded(name, content):
    return SimpleUploadedFile(name, content)


def next_request(request):
    clone = HttpRequest()
    clone.session = request.session
    return clone


def next_cookie_request(request):
    clone = HttpRequest()
    clone.COOKIES = dict(request.COOKIES)
    return clone


class ControlledFileStorage(FileSystemStorage):
    """
    A real filesystem storage that records operations and can reject writes.
    """

    def __init__(self, *args, event_log=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.event_log = event_log if event_log is not None else []
        self.fail_saves = set()
        self.fail_deletes = set()
        self.saved = []

    def save(self, name, content, max_length=None):
        content.seek(0)
        payload = content.read()
        content.seek(0)
        self.event_log.append(('save', name, payload))
        if name in self.fail_saves:
            self.event_log.append(('save-failed', name))
            raise StorageWriteError(name)
        stored_name = super().save(name, content, max_length=max_length)
        self.saved.append((name, stored_name, payload))
        return stored_name

    def delete(self, name):
        existed = self.exists(name)
        self.event_log.append(('delete', name, existed))
        if name in self.fail_deletes:
            raise StorageWriteError(name)
        return super().delete(name)

    def open(self, name, mode='rb'):
        self.event_log.append(('open', name))
        return super().open(name, mode)

    def read(self, name):
        with super().open(name, 'rb') as stored_file:
            return stored_file.read()

    def stored_contents(self):
        _, filenames = self.listdir('')
        return {name: self.read(name) for name in filenames}


class RecordingSessionStorage(SessionStorage):
    """
    Session storage that exposes the single metadata write and can fail it.
    """

    def __init__(self, *args, event_log=None, **kwargs):
        self.event_log = event_log if event_log is not None else []
        self.fail_metadata = False
        self.fail_metadata_after_write = False
        super().__init__(*args, **kwargs)

    @property
    def data(self):
        return SessionStorage._get_data(self)

    @data.setter
    def data(self, value):
        self.event_log.append(('metadata', value))
        if self.fail_metadata:
            raise MetadataWriteError(self.prefix)
        SessionStorage._set_data(self, value)
        if self.fail_metadata_after_write:
            raise MetadataWriteError(self.prefix)


class StorageTransactionMixin:

    def make_storage_dir(self):
        storage_dir = os.path.join(
            os.path.dirname(__file__),
            '_file_transactions_%s' % uuid.uuid4().hex,
        )
        os.makedirs(storage_dir)
        self.addCleanup(shutil.rmtree, storage_dir, True)
        return storage_dir

    def track(self, storage):
        self.storages.append(storage)
        return storage

    def close_opened_files(self):
        for storage in reversed(self.storages):
            storage.update_response(HttpResponse())


class StepFileTransactionTests(StorageTransactionMixin, TestCase):
    step = 'materials'

    def setUp(self):
        self.storages = []
        self.storage_dir = self.make_storage_dir()
        self.addCleanup(self.close_opened_files)

        self.events = []
        self.file_storage = ControlledFileStorage(
            location=self.storage_dir, event_log=self.events)
        self.request = get_request()
        self.storage = self.track(RecordingSessionStorage(
            'transaction', self.request, self.file_storage,
            event_log=self.events))

        self.commit_old_group()
        self.old_names = {
            field: self.storage.data['step_files'][self.step][field]['tmp_name']
            for field in ('A', 'B')
        }
        self.events.clear()

    def commit_old_group(self):
        self.storage.commit_step(
            self.step,
            step_data={'note': 'original'},
            files={
                'A': uploaded('A.txt', b'A-old'),
                'B': uploaded('B.txt', b'B-old'),
            },
        )

    def assert_old_group(self, storage):
        files = storage.get_step_files(self.step)
        files['A'].seek(0)
        files['B'].seek(0)
        self.assertEqual(files['A'].read(), b'A-old')
        self.assertEqual(files['B'].read(), b'B-old')
        self.assertEqual(storage.get_step_data(self.step), {'note': 'original'})

    def open_old_a(self):
        old_a = self.storage.get_step_files(self.step)['A']
        old_a.seek(0)
        self.assertEqual(old_a.read(), b'A-old')
        old_a.seek(0)
        return old_a

    def test_partial_write_failure_keeps_old_group_and_cleans_staged_file(self):
        old_a = self.open_old_a()
        self.events.clear()
        self.file_storage.fail_saves = {'B2.txt'}

        with self.assertRaises(StorageWriteError):
            self.storage.commit_step(
                self.step,
                step_data={'note': 'replacement'},
                files={
                    'A': uploaded('A2.txt', b'A2'),
                    'B': uploaded('B2.txt', b'B2'),
                },
            )

        # The first staged write succeeded, the second one failed, and no
        # metadata was written before the failure was observed.
        kinds = [event[0] for event in self.events]
        self.assertEqual(kinds[:3], ['save', 'save', 'save-failed'])
        self.assertEqual(
            [event[1] for event in self.events if event[0] == 'save'],
            ['A2.txt', 'B2.txt'],
        )
        self.assertNotIn('metadata', kinds)

        a2_name = next(
            stored_name for name, stored_name, _ in self.file_storage.saved
            if name == 'A2.txt'
        )
        self.assertIn(('delete', a2_name, True), self.events)
        self.assertFalse(self.file_storage.exists(a2_name))
        self.assertEqual(
            self.file_storage.stored_contents(),
            {'A.txt': b'A-old', 'B.txt': b'B-old'},
        )

        # The file opened for the page that is still being rendered was not
        # closed or replaced by the failed attempt.
        self.assertFalse(old_a.closed)
        old_a.seek(0)
        self.assertEqual(old_a.read(), b'A-old')

        later = self.track(RecordingSessionStorage(
            'transaction', next_request(self.request), self.file_storage))
        self.assert_old_group(later)
        self.assert_old_group(self.storage)

        self.storage.update_response(HttpResponse())
        self.assertTrue(old_a.closed)

    def test_successful_retry_publishes_new_group_and_retires_old_handle(self):
        old_a = self.open_old_a()
        self.file_storage.fail_saves = {'B2.txt'}
        with self.assertRaises(StorageWriteError):
            self.storage.commit_step(
                self.step,
                step_data={'note': 'replacement'},
                files={
                    'A': uploaded('A2.txt', b'A2'),
                    'B': uploaded('B2.txt', b'B2'),
                },
            )
        self.file_storage.fail_saves = set()
        self.events.clear()

        self.storage.commit_step(
            self.step,
            step_data={'note': 'replacement'},
            files={
                'A': uploaded('A2.txt', b'A2'),
                'B': uploaded('B2.txt', b'B2'),
            },
        )

        # The same storage instance immediately reads the newly committed
        # group, while the old handle stays open until the response is done.
        current = self.storage.get_step_files(self.step)
        self.assertEqual(current['A'].read(), b'A2')
        self.assertEqual(current['B'].read(), b'B2')
        self.assertEqual(
            self.storage.get_step_data(self.step), {'note': 'replacement'})
        self.assertFalse(old_a.closed)

        # A later request reads the same group from the real session.
        later = self.track(RecordingSessionStorage(
            'transaction', next_request(self.request), self.file_storage))
        later_files = later.get_step_files(self.step)
        self.assertEqual(later_files['A'].read(), b'A2')
        self.assertEqual(later_files['B'].read(), b'B2')
        self.assertEqual(later.get_step_data(self.step), {'note': 'replacement'})

        self.storage.update_response(HttpResponse())
        self.assertTrue(old_a.closed)
        self.assertFalse(self.file_storage.exists(self.old_names['A']))
        self.assertFalse(self.file_storage.exists(self.old_names['B']))
        self.assertEqual(
            self.file_storage.stored_contents(),
            {'A2.txt': b'A2', 'B2.txt': b'B2'},
        )

    def test_failed_immediate_cleanup_leaves_a_task_for_response(self):
        self.events.clear()
        self.file_storage.fail_saves = {'B2.txt'}
        self.file_storage.fail_deletes = {'A2.txt'}

        with self.assertRaises(StorageWriteError):
            self.storage.commit_step(
                self.step,
                step_data={'note': 'replacement'},
                files={
                    'A': uploaded('A2.txt', b'A2'),
                    'B': uploaded('B2.txt', b'B2'),
                },
            )

        self.assertEqual(self.storage.pending_cleanup, ['A2.txt'])
        self.assertTrue(self.file_storage.exists('A2.txt'))
        later = self.track(RecordingSessionStorage(
            'transaction', next_request(self.request), self.file_storage))
        self.assert_old_group(later)

        self.file_storage.fail_deletes = set()
        self.storage.update_response(HttpResponse())
        self.assertFalse(self.file_storage.exists('A2.txt'))

    def test_metadata_failure_rolls_back_new_files_and_keeps_consistent_group(self):
        old_a = self.open_old_a()
        self.events.clear()
        self.storage.fail_metadata = True

        with self.assertRaises(MetadataWriteError):
            self.storage.commit_step(
                self.step,
                step_data={'note': 'replacement'},
                files={
                    'A': uploaded('A2.txt', b'A2'),
                    'B': uploaded('B2.txt', b'B2'),
                },
            )

        # Both file writes precede the metadata write. The metadata write
        # failed, so both newly written files are removed again.
        self.assertEqual(
            [event[0] for event in self.events],
            ['save', 'save', 'metadata', 'delete', 'delete'],
        )
        self.assertEqual(
            [event[1] for event in self.events if event[0] == 'save'],
            ['A2.txt', 'B2.txt'],
        )
        self.assertTrue(all(
            event[2] for event in self.events if event[0] == 'delete'))
        self.assertEqual(
            self.file_storage.stored_contents(),
            {'A.txt': b'A-old', 'B.txt': b'B-old'},
        )
        self.assertFalse(old_a.closed)

        self.storage.fail_metadata = False
        later = self.track(RecordingSessionStorage(
            'transaction', next_request(self.request), self.file_storage))
        self.assert_old_group(later)
        self.assert_old_group(self.storage)

        self.storage.update_response(HttpResponse())
        self.assertTrue(old_a.closed)

    def test_metadata_failure_after_write_restores_previous_snapshot(self):
        self.events.clear()
        self.storage.fail_metadata_after_write = True

        with self.assertRaises(MetadataWriteError):
            self.storage.commit_step(
                self.step,
                step_data={'note': 'replacement'},
                files={
                    'A': uploaded('A2.txt', b'A2'),
                    'B': uploaded('B2.txt', b'B2'),
                },
            )

        self.storage.fail_metadata_after_write = False
        self.assertEqual(
            [event[0] for event in self.events],
            ['save', 'save', 'metadata', 'metadata', 'delete', 'delete'],
        )
        self.assertEqual(
            self.file_storage.stored_contents(),
            {'A.txt': b'A-old', 'B.txt': b'B-old'},
        )

        later = self.track(RecordingSessionStorage(
            'transaction', next_request(self.request), self.file_storage))
        self.assert_old_group(later)


class CookieStepFileTransactionTests(StorageTransactionMixin, TestCase):
    step = 'materials'

    def setUp(self):
        self.storages = []
        self.storage_dir = self.make_storage_dir()
        self.addCleanup(self.close_opened_files)

        self.events = []
        self.file_storage = ControlledFileStorage(
            location=self.storage_dir, event_log=self.events)
        self.request = get_request()
        self.storage = self.track(CookieStorage(
            'transaction', self.request, self.file_storage))
        self.storage.commit_step(
            self.step,
            step_data={'note': 'original'},
            files={
                'A': uploaded('A.txt', b'A-old'),
                'B': uploaded('B.txt', b'B-old'),
            },
        )
        self.round_trip_cookie()

    def round_trip_cookie(self):
        response = HttpResponse()
        self.storage.update_response(response)
        self.request.COOKIES[self.storage.prefix] = (
            response.cookies[self.storage.prefix].value)

    def test_partial_failure_keeps_old_group_in_cookie(self):
        self.file_storage.fail_saves = {'B2.txt'}
        with self.assertRaises(StorageWriteError):
            self.storage.commit_step(
                self.step,
                step_data={'note': 'replacement'},
                files={
                    'A': uploaded('A2.txt', b'A2'),
                    'B': uploaded('B2.txt', b'B2'),
                },
            )

        later = self.track(CookieStorage(
            'transaction', next_cookie_request(self.request),
            self.file_storage))
        files = later.get_step_files(self.step)
        self.assertEqual(files['A'].read(), b'A-old')
        self.assertEqual(files['B'].read(), b'B-old')
        self.assertEqual(later.get_step_data(self.step), {'note': 'original'})
        self.assertEqual(
            self.file_storage.stored_contents(),
            {'A.txt': b'A-old', 'B.txt': b'B-old'},
        )

    def test_successful_retry_replaces_group_in_cookie(self):
        self.storage.commit_step(
            self.step,
            step_data={'note': 'replacement'},
            files={
                'A': uploaded('A2.txt', b'A2'),
                'B': uploaded('B2.txt', b'B2'),
            },
        )
        self.round_trip_cookie()

        later = self.track(CookieStorage(
            'transaction', next_cookie_request(self.request),
            self.file_storage))
        files = later.get_step_files(self.step)
        self.assertEqual(files['A'].read(), b'A2')
        self.assertEqual(files['B'].read(), b'B2')
        self.assertEqual(later.get_step_data(self.step), {'note': 'replacement'})
