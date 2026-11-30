import sys
from collections import OrderedDict
from importlib import import_module

from django import forms, http
from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.storage import InMemoryStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import models
from django.template.response import TemplateResponse
from django.test import TestCase
from django.utils.datastructures import MultiValueDict

from formtools.wizard.views import (
    CookieWizardView, SessionWizardView, WizardRejection, WizardView,
)


class DummyRequest(http.HttpRequest):
    def __init__(self, POST=None):
        super().__init__()
        self.method = "POST" if POST else "GET"
        if POST is not None:
            self.POST.update(POST)
        self.session = {}
        self._dont_enforce_csrf_checks = True


def get_request(*args, **kwargs):
    request = DummyRequest(*args, **kwargs)
    engine = import_module(settings.SESSION_ENGINE)
    request.session = engine.SessionStore(None)
    return request


class Step1(forms.Form):
    name = forms.CharField()


class Step2(forms.Form):
    name = forms.CharField()


class Step3(forms.Form):
    data = forms.CharField()


class CustomKwargsStep1(Step1):

    def __init__(self, test=None, *args, **kwargs):
        self.test = test
        super().__init__(*args, **kwargs)


class TestModel(models.Model):
    name = models.CharField(max_length=100)

    class Meta:
        app_label = 'formtools'


class TestModelForm(forms.ModelForm):
    class Meta:
        model = TestModel
        fields = '__all__'


TestModelFormSet = forms.models.modelformset_factory(TestModel, form=TestModelForm, extra=2, fields='__all__')


class TestWizard(WizardView):
    storage_name = 'formtools.wizard.storage.session.SessionStorage'

    def dispatch(self, request, *args, **kwargs):
        response = super().dispatch(request, *args, **kwargs)
        return response, self

    def get_form_kwargs(self, step, *args, **kwargs):
        kwargs = super().get_form_kwargs(step, *args, **kwargs)
        if step == 'kwargs_test':
            kwargs['test'] = True
        return kwargs


class TestWizardWithInitAttrs(TestWizard):
    form_list = [Step1, Step2]
    condition_dict = {'step2': True}
    initial_dict = {'start': {'name': 'value1'}}
    instance_dict = {'start': User()}


class TestWizardWithTypeCheck(TestWizard):
    def done(self, form_list, **kwargs):
        assert isinstance(form_list, list), f"`form_list` was {type(form_list)}, should be a list"
        return http.HttpResponse("All good")


class TestWizardWithCustomGetFormList(TestWizard):

    form_list = [Step1]

    def get_form_list(self):
        return {'start': Step1, 'step2': Step2}


class RejectionStep2(Step2):
    upload = forms.FileField(required=False)


class RejectingWizard(TestWizard):
    file_storage = InMemoryStorage()

    def done(self, form_list, form_dict, **kwargs):
        if form_dict['start'].cleaned_data['name'] == 'reject':
            return self.reject('start', reason='Please correct the start value.')
        return http.HttpResponse('accepted', status=200)


class InactiveRejectionWizard(TestWizard):
    condition_dict = {
        'conditional': lambda wizard: (
            wizard.get_cleaned_data_for_step('info') or {}
        ).get('name') == 'show',
    }

    def done(self, form_list, **kwargs):
        return self.reject('conditional', reason='That section is no longer available.')


class ErrorWizard(TestWizard):
    def done(self, form_list, **kwargs):
        raise RuntimeError('business error')


class NormalDoneWizard(TestWizard):
    def done(self, form_list, **kwargs):
        return http.HttpResponse('ok', status=200)


class FormTests(TestCase):
    def post_to(self, view, request, data, files=None):
        request.method = 'POST'
        request.POST.clear()
        request.POST.update(data)
        request.FILES = MultiValueDict(files or {})
        return view(request)

    def test_form_init(self):
        testform = TestWizard.get_initkwargs([Step1, Step2])
        self.assertEqual(testform['form_list'], {'0': Step1, '1': Step2})

        testform = TestWizard.get_initkwargs([('start', Step1), ('step2', Step2)])
        self.assertEqual(testform['form_list'], {'start': Step1, 'step2': Step2})

        testform = TestWizard.get_initkwargs([Step1, Step2, ('finish', Step3)])
        self.assertEqual(testform['form_list'], {'0': Step1, '1': Step2, 'finish': Step3})

        testform = TestWizardWithInitAttrs.get_initkwargs()
        self.assertEqual(testform['form_list'], {'0': Step1, '1': Step2})

    def test_first_step(self):
        request = get_request()
        testform = TestWizard.as_view([Step1, Step2])
        response, instance = testform(request)
        self.assertEqual(instance.steps.current, '0')

        testform = TestWizard.as_view([('start', Step1), ('step2', Step2)])
        response, instance = testform(request)
        self.assertEqual(instance.steps.current, 'start')

    def test_persistence(self):
        testform = TestWizard.as_view([('start', Step1), ('step2', Step2)])
        request = get_request({'test_wizard-current_step': 'start', 'name': 'data1'})
        response, instance = testform(request)
        self.assertEqual(instance.steps.current, 'start')

        instance.storage.current_step = 'step2'

        testform2 = TestWizard.as_view([('start', Step1), ('step2', Step2)])
        request.POST = {'test_wizard-current_step': 'step2'}
        response, instance = testform2(request)
        self.assertEqual(instance.steps.current, 'step2')

    def test_form_condition(self):
        request = get_request()
        testform = TestWizard.as_view(
            [('start', Step1), ('step2', Step2), ('step3', Step3)],
            condition_dict={'step2': True}
        )
        response, instance = testform(request)
        self.assertEqual(instance.get_next_step(), 'step2')

        testform = TestWizard.as_view(
            [('start', Step1), ('step2', Step2), ('step3', Step3)],
            condition_dict={'step2': False}
        )
        response, instance = testform(request)
        self.assertEqual(instance.get_next_step(), 'step3')

        testform = TestWizardWithInitAttrs.as_view(
            [('start', Step1), ('step2', Step2), ('step3', Step3)]
        )
        response, instance = testform(request)
        self.assertEqual(instance.get_next_step(), 'step2')

    def test_form_condition_avoid_recursion(self):
        def subsequent_step_check(wizard):
            data = wizard.get_cleaned_data_for_step('step3') or {}
            return data.get('foo')

        testform = TestWizard.as_view(
            [('start', Step1), ('step2', Step2), ('step3', Step3)],
            condition_dict={'step3': subsequent_step_check}
        )
        request = get_request()
        old_limit = sys.getrecursionlimit()
        sys.setrecursionlimit(80)
        try:
            response, instance = testform(request)
            self.assertEqual(instance.get_next_step(), 'step2')
        except RecursionError:
            self.fail("RecursionError happened during wizard test.")
        finally:
            sys.setrecursionlimit(old_limit)

    def test_form_initial_multiple_calls_regression(self):
        def step2_condition(wizard):
            wizard.get_cleaned_data_for_step('start')
            return True

        class TestWizardWithTracking(TestWizard):
            condition_dict = {'step2': step2_condition}
            initial_call_count = 0

            def get_form_initial(self, step):
                self.initial_call_count += 1
                return super().get_form_initial(step)

        testform = TestWizardWithTracking.as_view(
            [('start', Step1), ('step2', Step2)]
        )
        request = get_request(
            {
                'test_wizard_with_tracking-current_step': 'start',
                'start-name': 'test'
            }
        )
        response, instance = testform(request)
        calls_during_submission = instance.initial_call_count
        self.assertLessEqual(calls_during_submission, 4)

    def test_form_list_pop_regression(self):
        request = get_request()
        testform = TestWizard.as_view([('start', Step1)])
        response, instance = testform(request)
        form_list = instance.get_form_list()
        self.assertEqual(form_list, OrderedDict([('start', Step1)]))
        form_list.pop('start')
        # This will raise IndexError with an empty cached form_list.
        instance.steps.first
        self.assertEqual(instance.get_form_list(), OrderedDict([('start', Step1)]))

    def test_cleaned_data_caching(self):
        class TrackedStep1(Step1):
            instantiation_count = 0

            def __init__(self, *args, **kwargs):
                TrackedStep1.instantiation_count += 1
                super().__init__(*args, **kwargs)

        testform = TestWizard.as_view([('start', TrackedStep1), ('step2', Step2)])
        request = get_request({
            'test_wizard-current_step': 'start',
            'start-name': 'test'
        })
        response, instance = testform(request)
        TrackedStep1.instantiation_count = 0
        cleaned_data_1 = instance.get_cleaned_data_for_step('start')
        cleaned_data_2 = instance.get_cleaned_data_for_step('start')
        self.assertEqual(TrackedStep1.instantiation_count, 1)
        self.assertEqual(cleaned_data_1, cleaned_data_2)
        self.assertTrue(hasattr(instance, '_cleaned_data_cache_start'))

    def test_form_list_mutation_regression(self):
        class PlaceholderForm(forms.Form):
            pass

        request = get_request()
        testform = TestWizard.as_view([('start', Step1), ('step2', PlaceholderForm)])
        response, instance = testform(request)
        self.assertEqual(
            instance.get_form_list(),
            OrderedDict([('start', Step1), ('step2', PlaceholderForm)]),
        )
        instance.form_list['step2'] = Step2
        self.assertEqual(
            instance.get_form_list(),
            OrderedDict([('start', Step1), ('step2', Step2)]),
        )
        self.assertIsInstance(instance.get_form('step2'), Step2)

    def test_form_condition_unstable(self):
        request = get_request()
        testform = TestWizard.as_view(
            [('start', Step1), ('step2', Step2), ('step3', Step3)],
            condition_dict={'step2': True}
        )
        response, instance = testform(request)
        self.assertEqual(instance.get_step_index('step2'), 1)
        self.assertEqual(instance.get_next_step('step2'), 'step3')
        instance.condition_dict['step2'] = False
        self.assertEqual(instance.get_step_index('step2'), None)
        self.assertEqual(instance.get_next_step('step2'), 'start')

    def test_form_kwargs(self):
        request = get_request()
        testform = TestWizard.as_view([
            ('start', Step1),
            ('kwargs_test', CustomKwargsStep1),
        ])
        response, instance = testform(request)
        self.assertEqual(instance.get_form_kwargs('start'), {})
        self.assertEqual(instance.get_form_kwargs('kwargs_test'), {'test': True})
        self.assertEqual(instance.get_form('kwargs_test').test, True)

    def test_form_prefix(self):
        request = get_request()
        testform = TestWizard.as_view([('start', Step1), ('step2', Step2)])
        response, instance = testform(request)
        self.assertEqual(instance.get_form_prefix(), 'start')
        self.assertEqual(instance.get_form_prefix('another'), 'another')

    def test_form_initial(self):
        request = get_request()
        testform = TestWizard.as_view(
            [('start', Step1), ('step2', Step2)],
            initial_dict={'start': {'name': 'value1'}}
        )
        response, instance = testform(request)
        self.assertEqual(instance.get_form_initial('start'), {'name': 'value1'})
        self.assertEqual(instance.get_form_initial('step2'), {})

        testform = TestWizardWithInitAttrs.as_view(
            [('start', Step1), ('step2', Step2)]
        )
        response, instance = testform(request)

        self.assertEqual(instance.get_form_initial('start'), {'name': 'value1'})
        self.assertEqual(instance.get_form_initial('step2'), {})

    def test_form_instance(self):
        request = get_request()
        the_instance = TestModel()
        testform = TestWizard.as_view(
            [('start', TestModelForm), ('step2', Step2)],
            instance_dict={'start': the_instance}
        )
        response, instance = testform(request)
        self.assertEqual(instance.get_form_instance('start'), the_instance)
        self.assertIsNone(instance.get_form_instance('non_exist_instance'))

        testform = TestWizardWithInitAttrs.as_view([('start', TestModelForm), ('step2', Step2)])
        response, instance = testform(request)
        self.assertEqual(
            instance.get_form_instance('start'),
            TestWizardWithInitAttrs.instance_dict['start']
        )

    def test_formset_instance(self):
        request = get_request()
        the_instance1, created = TestModel.objects.get_or_create(name='test object 1')
        the_instance2, created = TestModel.objects.get_or_create(name='test object 2')
        testform = TestWizard.as_view(
            [('start', TestModelFormSet), ('step2', Step2)],
            instance_dict={'start': TestModel.objects.filter(name='test object 1')}
        )
        response, instance = testform(request)
        self.assertEqual(list(instance.get_form_instance('start')), [the_instance1])
        self.assertEqual(instance.get_form_instance('non_exist_instance'), None)
        self.assertEqual(instance.get_form().initial_form_count(), 1)

    def test_done(self):
        request = get_request()
        testform = TestWizard.as_view([('start', Step1), ('step2', Step2)])
        response, instance = testform(request)
        self.assertRaises(NotImplementedError, instance.done, None)

    def test_goto_step_kwargs(self):
        """Any extra kwarg given to render_goto_step is added to response context."""
        request = get_request()
        testform = TestWizard.as_view([('start', Step1), ('step2', Step2)])
        _, instance = testform(request)
        response = instance.render_goto_step('start', context_var='Foo')
        self.assertIn('context_var', response.context_data.keys())

    def test_revalidation(self):
        request = get_request()
        testform = TestWizard.as_view([('start', Step1), ('step2', Step2)])
        response, instance = testform(request)
        instance.render_done(None)
        self.assertEqual(instance.storage.current_step, 'start')

    def test_rejection_preserves_draft_and_upload(self):
        request = get_request()
        testform = RejectingWizard.as_view([
            ('start', Step1),
            ('step2', RejectionStep2),
        ])
        response, instance = testform(request)
        self.assertEqual(response.status_code, 200)

        response, instance = self.post_to(testform, request, {
            f'{instance.prefix}-current_step': 'start',
            'start-name': 'reject',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(instance.steps.current, 'step2')

        upload = SimpleUploadedFile('draft.txt', b'draft data')
        response, instance = self.post_to(testform, request, {
            f'{instance.prefix}-current_step': 'step2',
            'step2-name': 'material',
        }, {'step2-upload': [upload]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(instance.steps.current, 'start')
        self.assertEqual(instance.storage.current_step, 'start')
        self.assertEqual(
            response.context_data['rejection_reason'],
            'Please correct the start value.',
        )
        self.assertIn(
            'Please correct the start value.',
            response.context_data['wizard']['form'].non_field_errors(),
        )
        self.assertEqual(
            instance.storage.get_step_data('step2')['step2-name'],
            'material',
        )
        tmp_name = instance.storage.data['step_files']['step2']['step2-upload']['tmp_name']
        self.assertTrue(RejectingWizard.file_storage.exists(tmp_name))

        response, instance = self.post_to(testform, request, {
            f'{instance.prefix}-current_step': 'start',
            'start-name': 'accept',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(instance.steps.current, 'step2')
        self.assertTrue(RejectingWizard.file_storage.exists(tmp_name))

        response, instance = self.post_to(testform, request, {
            f'{instance.prefix}-current_step': 'step2',
            'step2-name': 'material',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'accepted')
        self.assertEqual(instance.storage.current_step, None)
        self.assertEqual(instance.storage.data['step_data'], {})
        self.assertEqual(instance.storage.data['step_files'], {})
        self.assertFalse(RejectingWizard.file_storage.exists(tmp_name))

    def test_rejection_to_inactive_step_uses_first_active_step(self):
        request = get_request()
        testform = InactiveRejectionWizard.as_view([
            ('info', Step1),
            ('conditional', Step2),
            ('last', Step3),
        ])
        response, instance = testform(request)
        self.assertEqual(response.status_code, 200)

        response, instance = self.post_to(testform, request, {
            f'{instance.prefix}-current_step': 'info',
            'info-name': 'hide',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(instance.steps.current, 'last')

        response, instance = self.post_to(testform, request, {
            f'{instance.prefix}-current_step': 'last',
            'last-data': 'finished',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(instance.steps.current, 'info')
        self.assertEqual(instance.storage.current_step, 'info')
        self.assertNotIn('conditional', instance.get_form_list())
        rejection = response.context_data['rejection']
        self.assertEqual(rejection.step, 'info')
        self.assertEqual(rejection.requested_step, 'conditional')
        self.assertEqual(
            rejection.reason,
            'That section is no longer available.',
        )
        self.assertEqual(
            instance.storage.get_step_data('last')['last-data'],
            'finished',
        )

    def test_normal_done_response_still_resets_storage(self):
        request = get_request()
        testform = NormalDoneWizard.as_view([('start', Step1)])
        response, instance = testform(request)
        self.assertEqual(response.status_code, 200)
        response, instance = self.post_to(testform, request, {
            f'{instance.prefix}-current_step': 'start',
            'start-name': 'accepted',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'ok')
        self.assertEqual(instance.storage.current_step, None)
        self.assertEqual(instance.storage.data['step_data'], {})

    def test_done_errors_are_not_treated_as_rejections(self):
        request = get_request({'error_wizard-current_step': 'start', 'start-name': 'accepted'})
        testform = ErrorWizard.as_view([('start', Step1)])
        with self.assertRaisesMessage(RuntimeError, 'business error'):
            testform(request)

    def test_rejection_can_be_raised(self):
        class RaisingWizard(TestWizard):
            def done(self, form_list, **kwargs):
                raise WizardRejection('start', reason='Raised rejection')

        request = get_request()
        testform = RaisingWizard.as_view([('start', Step1)])
        response, instance = testform(request)
        response, instance = self.post_to(testform, request, {
            f'{instance.prefix}-current_step': 'start',
            'start-name': 'value',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(instance.steps.current, 'start')
        self.assertEqual(response.context_data['rejection_reason'], 'Raised rejection')

    def test_form_list_type(self):
        request = get_request({'test_wizard_with_type_check-current_step': 'start', 'start-name': 'data1'})
        testform = TestWizardWithTypeCheck.as_view([('start', Step1)])
        response, instance = testform(request)
        self.assertEqual(response.status_code, 200)

    def test_get_form_list_default(self):
        request = get_request()
        testform = TestWizard.as_view([('start', Step1)])
        response, instance = testform(request)

        form_list = instance.get_form_list()
        self.assertEqual(form_list, {'start': Step1})
        with self.assertRaises(KeyError):
            instance.get_form('step2')

    def test_get_form_list_custom(self):
        request = get_request()
        testform = TestWizardWithCustomGetFormList.as_view([('start', Step1)])
        response, instance = testform(request)

        form_list = instance.get_form_list()
        self.assertEqual(form_list, {'start': Step1, 'step2': Step2})
        self.assertIsInstance(instance.get_form('step2'), Step2)


class SessionFormTests(TestCase):
    def test_init(self):
        request = get_request()
        testform = SessionWizardView.as_view([('start', Step1)])
        self.assertIsInstance(testform(request), TemplateResponse)


class CookieFormTests(TestCase):
    def test_init(self):
        request = get_request()
        testform = CookieWizardView.as_view([('start', Step1)])
        self.assertIsInstance(testform(request), TemplateResponse)
