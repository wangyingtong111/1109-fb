import copy
from importlib import import_module

from django import forms
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.files.storage import InMemoryStorage
from django.http import HttpResponse
from django.test import RequestFactory, TestCase, override_settings

from formtools.wizard.migrations import (
    ConflictingStepMapping, MissingStepMapping, migrate_draft,
)
from formtools.wizard.storage.session import SessionStorage
from formtools.wizard.views import (
    NamedUrlSessionWizardView, SessionWizardView,
)


class ApplicantForm(forms.Form):
    name = forms.CharField()


class OptionalForm(forms.Form):
    note = forms.CharField(required=False)


class AttachmentForm(forms.Form):
    attachment = forms.FileField()


class AmountForm(forms.Form):
    amount = forms.IntegerField(min_value=100)


class VersionedWizardMixin:
    form_list = [
        ('applicant', ApplicantForm),
        ('optional', OptionalForm),
        ('attachment', AttachmentForm),
        ('amount', AmountForm),
    ]
    condition_dict = {'optional': True}
    draft_version = 2
    legacy_draft_version = 1
    step_migrations = {
        1: {
            'contacts': 'applicant',
            'amount': {'to': 'amount', 'revalidate': True},
        },
    }

    file_storage = InMemoryStorage()

    def done(self, form_list, **kwargs):
        return HttpResponse('done')


class VersionedWizard(VersionedWizardMixin, SessionWizardView):
    def dispatch(self, request, *args, **kwargs):
        response = super().dispatch(request, *args, **kwargs)
        return response, self


class NamedVersionedWizard(VersionedWizardMixin, NamedUrlSessionWizardView):
    def get_step_url(self, step):
        return f'/wizard/{step}/'


class ConflictingWizard(SessionWizardView):
    form_list = [
        ('personal', ApplicantForm),
        ('business', ApplicantForm),
    ]
    draft_version = 2
    legacy_draft_version = 1
    step_migrations = {
        1: {'details': ('personal', 'business')},
    }
    file_storage = InMemoryStorage()

    def dispatch(self, request, *args, **kwargs):
        response = super().dispatch(request, *args, **kwargs)
        return response, self

    def done(self, form_list, **kwargs):
        return HttpResponse('done')


class UndeclaredDraftWizard(VersionedWizardMixin, SessionWizardView):
    legacy_draft_version = None
    step_migrations = {'contacts': 'applicant'}

    def dispatch(self, request, *args, **kwargs):
        response = super().dispatch(request, *args, **kwargs)
        return response, self


def request_with_session(data=None, method='post'):
    factory = RequestFactory()
    if method == 'get':
        request = factory.get('/')
    else:
        request = factory.post('/', data=data or {})
    engine = import_module(settings.SESSION_ENGINE)
    request.session = engine.SessionStore(None)
    return request


def store_draft(
    storage_class, prefix, request, *, version, current_step, data,
    files=None,
):
    storage = storage_class(prefix, request, VersionedWizard.file_storage)
    storage.data = {
        'version': version,
        'step': current_step,
        'step_data': data,
        'step_files': {},
        'extra_data': {},
    }
    for step, step_files in (files or {}).items():
        storage.set_step_files(step, step_files)
    return storage


@override_settings(ROOT_URLCONF='tests.urls')
class DraftMigrationTests(TestCase):
    def test_rename_insertion_fields_files_and_position(self):
        data = {
            'version': 1,
            'step': 'contacts',
            'step_data': {
                'contacts': {'contacts-name': ['Alice']},
                'attachment': {
                    'attachment-attachment': ['old-file'],
                },
                'amount': {'amount-amount': ['10.00']},
            },
            'step_files': {
                'attachment': {
                    'attachment-attachment': {
                        'tmp_name': 'old-file',
                        'name': 'old.txt',
                        'content_type': 'text/plain',
                        'size': 7,
                        'charset': None,
                    },
                },
            },
        }
        result = migrate_draft(
            data,
            from_version=1,
            to_version=2,
            rules={'contacts': 'applicant', 'amount': {'revalidate': True}},
            current_steps=('applicant', 'optional', 'attachment', 'amount'),
            validation_versions={'amount': 2},
        )

        self.assertEqual(result.current_step, 'applicant')
        self.assertEqual(
            result.data['step_data']['applicant'],
            {'applicant-name': ['Alice']},
        )
        self.assertNotIn('optional', result.data['step_data'])
        self.assertEqual(
            set(result.data['step_files']['attachment']),
            {'attachment-attachment'},
        )
        self.assertEqual(result.invalid_steps, {'amount'})
        self.assertEqual(result.data['version'], 2)

    def test_conflict_does_not_change_original_data(self):
        data = {
            'version': 1,
            'step': 'details',
            'step_data': {'details': {'details-name': ['Alice']}},
            'step_files': {},
        }
        original = copy.deepcopy(data)
        with self.assertRaises(ConflictingStepMapping):
            migrate_draft(
                data,
                from_version=1,
                to_version=2,
                rules={'details': ('personal', 'business')},
                current_steps=('personal', 'business'),
            )
        self.assertEqual(data, original)

    def test_missing_mapping_does_not_change_original_data(self):
        data = {
            'version': 1,
            'step': 'legacy',
            'step_data': {'legacy': {'legacy-name': ['Alice']}},
            'step_files': {},
        }
        original = copy.deepcopy(data)
        with self.assertRaises(MissingStepMapping):
            migrate_draft(
                data,
                from_version=1,
                to_version=2,
                rules={},
                current_steps=('applicant',),
            )
        self.assertEqual(data, original)

    def test_versioned_migrations_are_composed(self):
        rules = {
            1: {'contacts': 'applicant'},
            2: {'applicant': 'primary_applicant'},
        }
        from_first = migrate_draft(
            {
                'version': 1,
                'step': 'contacts',
                'step_data': {'contacts': {'contacts-name': ['Alice']}},
                'step_files': {},
            },
            from_version=1,
            to_version=3,
            rules=rules,
            current_steps=('primary_applicant', 'optional'),
        )
        self.assertEqual(from_first.current_step, 'primary_applicant')
        self.assertEqual(
            from_first.data['step_data']['primary_applicant'],
            {'primary_applicant-name': ['Alice']},
        )

        from_second = migrate_draft(
            {
                'version': 2,
                'step': 'applicant',
                'step_data': {'applicant': {'applicant-name': ['Bob']}},
                'step_files': {},
            },
            from_version=2,
            to_version=3,
            rules=rules,
            current_steps=('primary_applicant', 'optional'),
        )
        self.assertEqual(from_second.current_step, 'primary_applicant')

    def test_view_migrates_once_and_revalidates_changed_step_first(self):
        request = request_with_session({
            'versioned_wizard-current_step': 'applicant',
            'applicant-name': 'Alice',
        })
        storage = SessionStorage('versioned_wizard', request)
        storage.data = {
            'version': 1,
            'step': 'contacts',
            'step_data': {
                'contacts': {'contacts-name': ['Alice']},
                'attachment': {'attachment-attachment': ['old-file']},
                'amount': {'amount-amount': ['10.00']},
            },
            'step_files': {},
            'extra_data': {},
        }

        view = VersionedWizard.as_view()
        response, instance = view(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(instance.storage.get_draft_version(), 2)
        self.assertEqual(instance.storage.current_step, 'optional')
        self.assertEqual(
            instance.storage.get_step_data('applicant')['applicant-name'],
            'Alice',
        )
        self.assertEqual(instance.storage.get_invalid_steps(), {'amount'})

        request = request_with_session({
            'versioned_wizard-current_step': 'optional',
            'optional-note': '',
        })
        request.session = storage.request.session
        view = VersionedWizard.as_view()
        _, instance = view(request)
        self.assertIsNone(instance._draft_migration)
        self.assertEqual(instance.storage.current_step, 'attachment')

    def test_undeclared_draft_uses_flat_migration_rules(self):
        request = request_with_session({
            'undeclared_draft_wizard-current_step': 'applicant',
            'applicant-name': 'Alice',
        })
        storage = SessionStorage('undeclared_draft_wizard', request)
        storage.data = {
            'step': 'contacts',
            'step_data': {'contacts': {'contacts-name': ['Alice']}},
            'step_files': {},
            'extra_data': {},
        }

        _, instance = UndeclaredDraftWizard.as_view()(request)
        self.assertEqual(instance.storage.get_draft_version(), 2)
        self.assertEqual(instance.storage.current_step, 'optional')
        self.assertEqual(
            instance.storage.get_step_data('applicant')['applicant-name'],
            'Alice',
        )

    def test_named_wizard_resumes_migrated_data_and_keeps_old_file(self):
        request = request_with_session(method='get')
        storage = store_draft(
            SessionStorage,
            'named_versioned_wizard',
            request,
            version=1,
            current_step='contacts',
            data={
                'contacts': {'contacts-name': ['Alice']},
                'attachment': {
                    'attachment-attachment': ['evidence.txt'],
                },
                'amount': {'amount-amount': ['10']},
            },
            files={
                'attachment': {
                    'attachment-attachment': SimpleUploadedFile(
                        'evidence.txt', b'evidence',
                    ),
                },
            },
        )
        stored_file = storage.get_step_files('attachment')[
            'attachment-attachment'
        ]

        view = NamedVersionedWizard.as_view(url_name='versioned_wizard')
        response = view(request)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/wizard/applicant/')

        request = request_with_session(method='get')
        request.session = storage.request.session
        response = view(request, step='applicant')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context_data['wizard']['form']['name'].value(),
            'Alice',
        )

        request = request_with_session(method='get')
        request.session = storage.request.session
        response = view(request, step='contacts')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/wizard/applicant/')

        request = request_with_session(method='get')
        request.session = storage.request.session
        response = view(request, step='optional')
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            response.context_data['wizard']['form']['note'].value(),
            (None, ''),
        )

        request = request_with_session(method='get')
        request.session = storage.request.session
        response = view(request, step='attachment')
        self.assertEqual(response.status_code, 200)
        with response.context_data['wizard']['form'].files[
            'attachment-attachment'
        ] as migrated_file:
            self.assertEqual(migrated_file.read(), b'evidence')
        stored_file.close()

        request = request_with_session(method='get')
        request.session = storage.request.session
        response = view(request, step='done')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/wizard/amount/')

    def test_conflict_error_preserves_old_session_and_file(self):
        request = request_with_session()
        storage = store_draft(
            SessionStorage,
            'conflicting_wizard',
            request,
            version=1,
            current_step='details',
            data={'details': {'details-name': ['Alice']}},
            files={
                'details': {
                    'details-name': SimpleUploadedFile(
                        'evidence.txt', b'evidence',
                    ),
                },
            },
        )

        view = ConflictingWizard.as_view()
        response, instance = view(request)
        self.assertEqual(response.status_code, 400)
        self.assertIn('details', response.context_data['migration_error'].args[0])
        self.assertEqual(instance.storage.get_draft_version(), 1)
        self.assertEqual(instance.storage.current_step, 'details')
        self.assertIn('details', instance.storage.data['step_data'])
        self.assertNotIn('personal', instance.storage.data['step_data'])

        reloaded = SessionStorage(
            'conflicting_wizard', request, VersionedWizard.file_storage,
        )
        self.assertEqual(reloaded.get_draft_version(), 1)
        with reloaded.get_step_files('details')['details-name'] as file:
            self.assertEqual(file.read(), b'evidence')

    def test_two_versions_are_migrated_independently(self):
        view = NamedVersionedWizard.as_view(url_name='versioned_wizard')

        first_request = request_with_session(method='get')
        first_storage = store_draft(
            SessionStorage,
            'named_versioned_wizard',
            first_request,
            version=1,
            current_step='contacts',
            data={'contacts': {'contacts-name': ['First']}},
        )
        first_response = view(first_request)
        self.assertEqual(first_response['Location'], '/wizard/applicant/')

        second_request = request_with_session(method='get')
        second_storage = store_draft(
            SessionStorage,
            'named_versioned_wizard',
            second_request,
            version=2,
            current_step='optional',
            data={'applicant': {'applicant-name': ['Second']}},
        )
        second_response = view(second_request)
        self.assertEqual(second_response['Location'], '/wizard/optional/')
        self.assertEqual(second_storage.get_draft_version(), 2)

        first_request = request_with_session(method='get')
        first_request.session = first_storage.request.session
        first_response = view(first_request, step='applicant')
        self.assertEqual(first_response.status_code, 200)
        migrated_storage = SessionStorage(
            'named_versioned_wizard',
            first_request,
            VersionedWizard.file_storage,
        )
        self.assertEqual(migrated_storage.get_draft_version(), 2)
        self.assertEqual(
            migrated_storage.get_step_data('applicant')['applicant-name'],
            'First',
        )
        self.assertEqual(second_storage.get_draft_version(), 2)
