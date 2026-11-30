import sys
import os
from collections import OrderedDict
from importlib import import_module

from django import forms, http
from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.files.storage import FileSystemStorage
from django.db import models
from django.http import QueryDict
from django.template.response import TemplateResponse
from django.test import TestCase

from formtools.wizard.views import (
    CookieWizardView, SessionWizardView, WizardView,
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


class NestedStep(forms.Form):
    title = forms.CharField(required=False)
    note = forms.CharField()

    def clean(self):
        cleaned_data = super().clean()
        if not cleaned_data.get('title'):
            cleaned_data['title'] = None
        if 'note' in cleaned_data:
            shared_container = ['shared', 'item']
            cleaned_data['first_ref'] = shared_container
            cleaned_data['second_ref'] = shared_container
        return cleaned_data


class UploadStep(forms.Form):
    tags = forms.CharField()
    document = forms.FileField()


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


test_upload_location = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    '.test_wizard_uploads',
)
os.makedirs(test_upload_location, exist_ok=True)
temp_storage = FileSystemStorage(location=test_upload_location)


class FileTestWizard(TestWizard):
    file_storage = temp_storage

    def done(self, form_list, **kwargs):
        return http.HttpResponse('done')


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


class FormTests(TestCase):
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

    def test_cleaned_data_caller_mutation_isolation(self):
        testform = FileTestWizard.as_view([('start', NestedStep), ('finish', Step3)])
        request = get_request({
            'file_test_wizard-current_step': 'start',
            'start-title': 'preview title',
            'start-note': 'a note',
        })
        response, instance = testform(request)

        preview_data = instance.get_cleaned_data_for_step('start')
        # The preview view may freely change its own presentation structure.
        preview_data['first_ref'].append('changed by preview')
        preview_data['new_key'] = ['mutable', 'list']
        del preview_data['note']

        condition_data = instance.get_cleaned_data_for_step('start')
        self.assertEqual(condition_data['title'], 'preview title')
        self.assertEqual(condition_data['note'], 'a note')
        self.assertEqual(condition_data['first_ref'], ['shared', 'item'])
        self.assertNotIn('new_key', condition_data)

    def test_cleaned_data_preserves_shared_nested_container(self):
        testform = FileTestWizard.as_view([('start', NestedStep), ('finish', Step3)])
        request = get_request({
            'file_test_wizard-current_step': 'start',
            'start-note': 'a note',
        })
        response, instance = testform(request)

        result = instance.get_cleaned_data_for_step('start')
        self.assertIs(result['first_ref'], result['second_ref'])
        result['first_ref'].append('mutation')
        self.assertEqual(result['second_ref'], ['shared', 'item', 'mutation'])

        again = instance.get_cleaned_data_for_step('start')
        self.assertIs(again['first_ref'], again['second_ref'])
        self.assertEqual(again['first_ref'], ['shared', 'item'])

    def test_cleaned_data_copies_other_container_types(self):
        class ContainerStep(forms.Form):
            def clean(self):
                return {
                    'choices': {'a', 'b'},
                    'pair': ('x', ['y']),
                }

        testform = FileTestWizard.as_view([('start', ContainerStep), ('finish', Step3)])
        request = get_request({'file_test_wizard-current_step': 'start'})
        response, instance = testform(request)

        first = instance.get_cleaned_data_for_step('start')
        second = instance.get_cleaned_data_for_step('start')
        self.assertIsNot(first, second)
        self.assertEqual(first, second)
        self.assertIsInstance(first['choices'], set)
        self.assertIsInstance(first['pair'], tuple)
        first['choices'].add('c')
        first['pair'][1].append('z')
        self.assertEqual(second['choices'], {'a', 'b'})
        self.assertEqual(second['pair'], ('x', ['y']))

    def test_cleaned_data_optional_field_none_is_cached(self):
        testform = FileTestWizard.as_view([('start', NestedStep), ('finish', Step3)])
        request = get_request({
            'file_test_wizard-current_step': 'start',
            'start-note': 'a note',
        })
        response, instance = testform(request)

        first = instance.get_cleaned_data_for_step('start')
        second = instance.get_cleaned_data_for_step('start')
        self.assertIsNone(first['title'])
        self.assertIsNone(second['title'])
        self.assertIsNot(first, second)
        self.assertIsNot(first['first_ref'], second['first_ref'])
        self.assertEqual(first, second)

    def test_cleaned_data_keeps_file_object_and_does_not_read_stream(self):
        testform = FileTestWizard.as_view([('start', UploadStep), ('finish', Step3)])
        upload = SimpleUploadedFile('resume.txt', b'work file contents')
        request = get_request({
            'file_test_wizard-current_step': 'start',
            'start-tags': 'work',
        })
        request.FILES['start-document'] = upload
        response, instance = testform(request)

        preview_data = instance.get_cleaned_data_for_step('start')
        self.assertEqual(preview_data['tags'], 'work')
        self.assertEqual(preview_data['document'].name, 'resume.txt')
        # Moving presentation-only data and the file cursor must not affect
        # the file object handed out through the normal entry points.
        preview_data['tags'] = 'mutated'
        preview_data['document'].seek(0, 2)

        condition_data = instance.get_cleaned_data_for_step('start')
        self.assertEqual(condition_data['tags'], 'work')
        self.assertIs(condition_data['document'], preview_data['document'])
        document = condition_data['document']
        self.assertFalse(document.closed)
        document.seek(0)
        self.assertEqual(document.read(), b'work file contents')
        # The handle is released through its normal lifecycle before the
        # stored file is removed.
        document.close()
        for name in temp_storage.listdir('')[1]:
            temp_storage.delete(name)

    def test_cleaned_data_only_invalidated_for_resaved_step(self):
        class TrackedForm(forms.Form):
            content = forms.CharField()

        class TrackedStep1(TrackedForm):
            validation_count = 0

            def is_valid(self):
                TrackedStep1.validation_count += 1
                return super().is_valid()

        class TrackedStep2(TrackedForm):
            validation_count = 0

            def is_valid(self):
                TrackedStep2.validation_count += 1
                return super().is_valid()

        testform = FileTestWizard.as_view(
            [('start', TrackedStep1), ('step2', TrackedStep2)]
        )
        request = get_request({
            'file_test_wizard-current_step': 'start',
            'start-content': 'first',
        })
        response, instance = testform(request)
        TrackedStep1.validation_count = 0
        TrackedStep2.validation_count = 0

        instance.get_cleaned_data_for_step('start')
        instance.get_cleaned_data_for_step('step2')
        # Repeated reads of the same validated input do not validate again.
        instance.get_cleaned_data_for_step('start')
        self.assertEqual(TrackedStep1.validation_count, 1)
        self.assertEqual(TrackedStep2.validation_count, 1)

        # Save new input for the existing step and redispatch the same view
        # instance, so its in-memory cleaned-data cache is still available.
        post_data = QueryDict(mutable=True)
        post_data.update({
            'file_test_wizard-current_step': 'start',
            'start-content': 'second',
        })
        request.POST = post_data
        instance.dispatch(request)
        start_post_count = TrackedStep1.validation_count
        step2_post_count = TrackedStep2.validation_count

        # Reading the resaved step validates the new input once and returns
        # the fresh value; the untouched step is never revalidated.
        self.assertEqual(
            instance.get_cleaned_data_for_step('start'),
            {'content': 'second'},
        )
        self.assertEqual(TrackedStep1.validation_count, start_post_count + 1)
        self.assertIsNone(instance.get_cleaned_data_for_step('step2'))
        self.assertEqual(TrackedStep2.validation_count, step2_post_count)
        # A second read within the follow-up request uses the cache.
        instance.get_cleaned_data_for_step('start')
        instance.get_cleaned_data_for_step('step2')
        self.assertEqual(TrackedStep1.validation_count, start_post_count + 1)
        self.assertEqual(TrackedStep2.validation_count, step2_post_count)

    def test_condition_sees_canonical_data_after_caller_mutation(self):
        seen = []

        def step2_condition(wizard):
            data = wizard.get_cleaned_data_for_step('start')
            if data is None:
                return False
            seen.append(data)
            return data['name'] == 'keep'

        class ConditionWizard(FileTestWizard):
            condition_dict = {'step2': step2_condition}

        testform = ConditionWizard.as_view([('start', Step1), ('step2', Step2)])
        request = get_request({
            'condition_wizard-current_step': 'start',
            'start-name': 'keep',
        })
        response, instance = testform(request)

        mutated = instance.get_cleaned_data_for_step('start')
        mutated['name'] = 'tampered'
        self.assertEqual(instance.get_next_step('start'), 'step2')
        self.assertEqual(seen[-1]['name'], 'keep')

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
