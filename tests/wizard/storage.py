import os
import tempfile
from datetime import datetime
from importlib import import_module

from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.storage import FileSystemStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import HttpRequest, HttpResponse

temp_storage_location = tempfile.mkdtemp(dir=os.environ.get('DJANGO_TEST_TEMP_DIR'))
temp_storage = FileSystemStorage(location=temp_storage_location)


def get_request():
    request = HttpRequest()
    engine = import_module(settings.SESSION_ENGINE)
    request.session = engine.SessionStore(None)
    return request


class TestStorage:
    def setUp(self):
        self.testuser, created = User.objects.get_or_create(username='testuser1')

    def test_current_step(self):
        request = get_request()
        storage = self.get_storage()('wizard1', request, None)
        my_step = 2

        self.assertEqual(storage.current_step, None)

        storage.current_step = my_step
        self.assertEqual(storage.current_step, my_step)

        storage.reset()
        self.assertEqual(storage.current_step, None)

        storage.current_step = my_step
        storage2 = self.get_storage()('wizard2', request, None)
        self.assertEqual(storage2.current_step, None)

    def test_step_data(self):
        request = get_request()
        storage = self.get_storage()('wizard1', request, None)
        step1 = 'start'
        step_data1 = {'field1': 'data1',
                      'field2': 'data2',
                      'field3': datetime.now(),
                      'field4': self.testuser}

        self.assertEqual(storage.get_step_data(step1), None)

        storage.set_step_data(step1, step_data1)
        self.assertEqual(storage.get_step_data(step1), step_data1)

        storage.reset()
        self.assertEqual(storage.get_step_data(step1), None)

        storage.set_step_data(step1, step_data1)
        storage2 = self.get_storage()('wizard2', request, None)
        self.assertEqual(storage2.get_step_data(step1), None)

    def test_extra_context(self):
        request = get_request()
        storage = self.get_storage()('wizard1', request, None)
        extra_context = {'key1': 'data1',
                         'key2': 'data2',
                         'key3': datetime.now(),
                         'key4': self.testuser}

        self.assertEqual(storage.extra_data, {})

        storage.extra_data = extra_context
        self.assertEqual(storage.extra_data, extra_context)

        storage.reset()
        self.assertEqual(storage.extra_data, {})

        storage.extra_data = extra_context
        storage2 = self.get_storage()('wizard2', request, None)
        self.assertEqual(storage2.extra_data, {})

    def test_extra_context_key_persistence(self):
        request = get_request()
        storage = self.get_storage()('wizard1', request, None)

        self.assertFalse('test' in storage.extra_data)

        storage.extra_data['test'] = True

        self.assertTrue('test' in storage.extra_data)

    def test_reset_deletes_tmp_files(self):
        request = get_request()
        storage = self.get_storage()('wizard1', request, temp_storage)

        step = 'start'
        file_ = SimpleUploadedFile('file.txt', b'content')
        storage.set_step_files(step, {'file': file_})

        with storage.get_step_files(step)['file'] as file:
            tmp_name = file.name

        self.assertTrue(storage.file_storage.exists(tmp_name))

        storage.reset()
        storage.update_response(HttpResponse())
        self.assertFalse(storage.file_storage.exists(tmp_name))

    def test_replace_step_file_returns_new_content_and_deletes_old(self):
        request = get_request()
        storage = self.get_storage()('wizard1', request, temp_storage)

        step = 'start'
        old_file = SimpleUploadedFile('old.txt', b'old content')
        storage.set_step_files(step, {'file': old_file})

        # Read the old attachment once, as the preview does before resubmitting.
        reloaded_old = storage.get_step_files(step)['file']
        old_tmp_name = reloaded_old.name
        self.assertEqual(reloaded_old.read(), b'old content')

        # Replace the same attachment with a new upload.
        new_file = SimpleUploadedFile('new.txt', b'new content')
        storage.set_step_files(step, {'file': new_file})

        # Re-reading must return the replacement rather than the cached old one.
        reloaded_new = storage.get_step_files(step)['file']
        self.assertEqual(reloaded_new.read(), b'new content')
        self.assertNotEqual(reloaded_new.name, old_tmp_name)

        # Once rendering is done the old temp file is recycled while the new one
        # is still present.
        storage.update_response(HttpResponse())
        self.assertFalse(storage.file_storage.exists(old_tmp_name))
        self.assertTrue(storage.file_storage.exists(reloaded_new.name))

    def test_replace_step_file_keeps_other_attachments(self):
        request = get_request()
        storage = self.get_storage()('wizard1', request, temp_storage)

        step = 'start'
        storage.set_step_files(step, {
            'file1': SimpleUploadedFile('old.txt', b'old content'),
            'file2': SimpleUploadedFile('other.txt', b'other content'),
        })
        other_tmp_name = storage.get_step_files(step)['file2'].name

        storage.set_step_files(step, {
            'file1': SimpleUploadedFile('new.txt', b'new content'),
        })

        files = storage.get_step_files(step)
        self.assertEqual(files['file1'].read(), b'new content')
        self.assertEqual(files['file2'].read(), b'other content')

        storage.update_response(HttpResponse())
        self.assertTrue(storage.file_storage.exists(other_tmp_name))

    def test_set_step_files_failure_keeps_existing_attachment(self):
        class FailingStorage(self.get_storage()):
            def save(self, name, content, *args, **kwargs):
                if name == 'broken.txt':
                    raise OSError('unable to write temp file')
                return super().save(name, content, *args, **kwargs)

        request = get_request()
        storage = FailingStorage('wizard1', request, temp_storage)

        step = 'start'
        storage.set_step_files(step, {'file': SimpleUploadedFile('old.txt', b'old content')})
        old_tmp_name = storage.get_step_files(step)['file'].name

        with self.assertRaises(OSError):
            storage.set_step_files(step, {'file': SimpleUploadedFile('broken.txt', b'new content')})

        # The original attachment stays readable and its temp file survives.
        reloaded = storage.get_step_files(step)['file']
        self.assertEqual(reloaded.name, old_tmp_name)
        self.assertEqual(reloaded.read(), b'old content')
        self.assertTrue(storage.file_storage.exists(old_tmp_name))
