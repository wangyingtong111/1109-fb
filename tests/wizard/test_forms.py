import sys
from collections import OrderedDict
from importlib import import_module

from django import forms, http
from django.conf import settings
from django.contrib.auth.models import User
from django.db import models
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

    def test_condition_failure_is_retryable_with_reentrant_next_step(self):
        class ExtraConditionError(Exception):
            pass

        state = {'extra_should_fail': True}

        def extra_condition(wizard):
            # Reading the already saved data is the point at which the first
            # evaluation blows up; the second one explicitly drops the step.
            wizard.get_cleaned_data_for_step('start')
            if state['extra_should_fail']:
                raise ExtraConditionError('boom')
            return False

        def step2_condition(wizard):
            # Reenters the form-list resolution through a form entry point to
            # decide whether the next page is included.
            data = wizard.get_cleaned_data_for_step('start') or {}
            return bool(data.get('name'))

        request = get_request()
        testform = TestWizard.as_view(
            [('start', Step1), ('step2', Step2), ('step3', Step3),
             ('extra', Step1)],
            condition_dict={'step2': True, 'extra': False},
        )
        _, instance = testform(request)
        instance.condition_dict = {
            'step2': step2_condition,
            'extra': extra_condition,
        }

        # First round: the genuine exception is reported untouched and no
        # intermediate step list is cached for subsequent public queries.
        with self.assertRaises(ExtraConditionError):
            instance.get_form_list()
        with self.assertRaises(ExtraConditionError):
            instance.get_next_step()

        # Retry on the same wizard instance with the same saved input. The
        # reentrant condition now succeeds and the extra step stays excluded.
        instance.storage.set_step_data(
            'start', {'start-name': ['Ada']}
        )
        state['extra_should_fail'] = False

        self.assertEqual(
            instance.get_form_list(),
            OrderedDict([('start', Step1), ('step2', Step2),
                         ('step3', Step3)]),
        )
        self.assertEqual(instance.get_next_step('start'), 'step2')
        self.assertEqual(instance.get_next_step('step3'), None)
        self.assertNotIn('extra', instance.get_form_list())

        # The previously failing request must not surface through navigation.
        self.assertEqual(instance.get_step_index('step3'), 2)

    def test_failed_evaluation_keeps_recursion_only_list_private(self):
        class LateConditionError(Exception):
            pass

        seen_during_recursion = []

        def early_condition(wizard):
            # The earlier callback successfully reads the temporary step graph
            # that only exists for the duration of the recursive call.
            seen_during_recursion.append(list(wizard.get_form_list().keys()))
            return True

        def late_condition(wizard):
            raise LateConditionError('later callback fails')

        request = get_request()
        testform = TestWizard.as_view(
            [('start', Step1), ('middle', Step2), ('late', Step3)],
            condition_dict={'middle': True, 'late': True},
        )
        _, instance = testform(request)
        instance.condition_dict = {
            'middle': early_condition,
            'late': late_condition,
        }

        with self.assertRaises(LateConditionError):
            instance.get_form_list()

        self.assertEqual(seen_during_recursion, [['start']])

        # After the failure the recursion-only partial graph must not be
        # observable; another failure keeps the guard released as well.
        with self.assertRaises(LateConditionError):
            instance.get_form_list()
        with self.assertRaises(LateConditionError):
            instance.get_next_step()

        # Guard is released: once the later condition succeeds the full public
        # list in original order is available.
        instance.condition_dict['late'] = True
        self.assertEqual(
            instance.get_form_list(),
            OrderedDict([('start', Step1), ('middle', Step2),
                         ('late', Step3)]),
        )

    def test_nested_evaluation_failures_unwind_independently(self):
        class InnerConditionError(Exception):
            pass

        class OuterConditionError(Exception):
            pass

        class FailingInnerForm(forms.Form):
            def __init__(self, *args, **kwargs):
                raise InnerConditionError('inner boom')

        def outer_condition(wizard):
            try:
                # A nested query through the public form entry point failing
                # independently while the outer list is being resolved.
                wizard.get_cleaned_data_for_step('inner')
            except InnerConditionError:
                # The inner failure unwinds here; the outer condition then
                # reports its own distinct failure.
                raise OuterConditionError('outer boom')
            return True

        request = get_request()
        testform = TestWizard.as_view(
            [('start', Step1), ('inner', FailingInnerForm), ('outer', Step3)],
            condition_dict={'inner': True, 'outer': True},
        )
        _, instance = testform(request)
        instance.condition_dict = {'outer': outer_condition}

        with self.assertRaises(OuterConditionError):
            instance.get_form_list()

        # A second consecutive failure still leaves the reentrancy guard
        # released so a later evaluation can complete.
        with self.assertRaises(OuterConditionError):
            instance.get_form_list()

        instance.condition_dict = {}
        self.assertEqual(
            instance.get_form_list(),
            OrderedDict([('start', Step1), ('inner', FailingInnerForm),
                         ('outer', Step3)]),
        )

    def test_condition_error_propagates_through_public_navigation(self):
        class NavigationConditionError(Exception):
            pass

        def failing_condition(wizard):
            raise NavigationConditionError('public entry boom')

        request = get_request()
        testform = TestWizard.as_view(
            [('start', Step1), ('step2', Step2)],
            condition_dict={'step2': failing_condition},
        )
        # The exception surfaces unchanged through the real GET dispatch and
        # the steps navigation helper, instead of being swallowed or cached.
        with self.assertRaises(NavigationConditionError):
            testform(request)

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
