from django.core.exceptions import ValidationError
from django.test import RequestFactory

import waffle
import waffle.models
from waffle.models import (
    Experiment,
    ExperimentVariant,
    validate_experiment_variants,
)
from waffle.tests.base import TestCase
from waffle.testutils import override_experiment_bucket, override_flag


def get(bucket=None):
    request = RequestFactory().get('/foo')
    if bucket is not None:
        request.waffle_bucket = bucket
    return request


def make_experiment(name='demo', a=(0, 20), b=(20, 45), a_enabled=True,
                    b_enabled=True, prefix='flag'):
    flag_model = waffle.get_waffle_flag_model()
    flag_model.objects.get_or_create(name=f'{prefix}_a')
    flag_model.objects.get_or_create(name=f'{prefix}_b')
    experiment = Experiment.objects.create(name=name)
    ExperimentVariant.objects.create(
        experiment=experiment, flag_name=f'{prefix}_a',
        range_start=a[0], range_end=a[1], enabled=a_enabled,
    )
    ExperimentVariant.objects.create(
        experiment=experiment, flag_name=f'{prefix}_b',
        range_start=b[0], range_end=b[1], enabled=b_enabled,
    )
    return experiment


class ExperimentAssignmentTests(TestCase):
    databases = {'default'}

    def setUp(self):
        super().setUp()
        make_experiment()

    def test_control_bucket_reads_false_in_any_order(self):
        # The service reads B before A; bucket 70 is outside both ratios.
        request = get(bucket=70)
        assert waffle.flag_is_active(request, 'flag_b') is False
        assert waffle.flag_is_active(request, 'flag_a') is False

        receipt = waffle.get_experiment_receipt(request, 'demo')
        assert receipt.variant is None
        assert receipt.reason == 'control'
        assert receipt.bucket == 70
        assert waffle.experiment_is_active(request, 'demo') is False

    def test_bucket_36_only_b_is_active(self):
        request = get(bucket=36)
        assert waffle.flag_is_active(request, 'flag_b') is True
        assert waffle.flag_is_active(request, 'flag_a') is False

        receipt = waffle.get_experiment_receipt(request, 'demo')
        assert receipt.variant == 'flag_b'
        assert receipt.reason == 'assigned'
        assert waffle.experiment_is_active(request, 'demo') is True

    def test_read_order_does_not_change_assignment(self):
        first = get(bucket=10)
        assert waffle.flag_is_active(first, 'flag_a') is True
        assert waffle.flag_is_active(first, 'flag_b') is False

        second = get(bucket=10)
        assert waffle.flag_is_active(second, 'flag_b') is False
        assert waffle.flag_is_active(second, 'flag_a') is True

    def test_repeated_reads_share_one_receipt(self):
        request = get(bucket=36)
        waffle.flag_is_active(request, 'flag_b')
        receipt = waffle.get_experiment_receipt(request, 'demo')
        waffle.flag_is_active(request, 'flag_a')
        waffle.flag_is_active(request, 'flag_b')
        assert waffle.get_experiment_receipt(request, 'demo') is receipt

    def test_mid_request_config_change_keeps_original_assignment(self):
        request = get(bucket=70)
        assert waffle.flag_is_active(request, 'flag_a') is False
        original = waffle.get_experiment_receipt(request, 'demo')

        # Ratios are switched so bucket 70 would now fall inside B.
        variant = ExperimentVariant.objects.get(flag_name='flag_b')
        variant.range_end = 90
        variant.save()

        # Reading B later in the same visit still obeys the original
        # assignment and its configuration snapshot.
        assert waffle.flag_is_active(request, 'flag_b') is False
        receipt = waffle.get_experiment_receipt(request, 'demo')
        assert receipt is original
        assert receipt.variants == (
            ('flag_a', '0.0', '20.0', True),
            ('flag_b', '20.0', '45.0', True),
        )

        # The next application (request) uses the new configuration.
        new_request = get(bucket=70)
        assert waffle.flag_is_active(new_request, 'flag_b') is True

    def test_other_experiment_does_not_reuse_assignment(self):
        flag_model = waffle.get_waffle_flag_model()
        flag_model.objects.create(name='flag_c')
        other = Experiment.objects.create(name='other_campaign')
        ExperimentVariant.objects.create(
            experiment=other, flag_name='flag_c',
            range_start=0, range_end=100,
        )

        request = get(bucket=70)
        assert waffle.flag_is_active(request, 'flag_a') is False
        assert waffle.flag_is_active(request, 'flag_c') is True

        demo_receipt = waffle.get_experiment_receipt(request, 'demo')
        other_receipt = waffle.get_experiment_receipt(request, 'other_campaign')
        assert demo_receipt.variant is None
        assert other_receipt.variant == 'flag_c'
        assert demo_receipt is not other_receipt

    def test_unavailable_candidate_keeps_its_buckets(self):
        make_experiment(name='paused', b_enabled=False, prefix='paused')

        # Bucket 36 belongs to the unavailable B: explicitly no
        # candidate is adopted, and the bucket is not handed to A.
        request = get(bucket=36)
        assert waffle.flag_is_active(request, 'paused_b') is False
        assert waffle.flag_is_active(request, 'paused_a') is False
        receipt = waffle.get_experiment_receipt(request, 'paused')
        assert receipt.variant is None
        assert receipt.reason == 'variant_unavailable'
        assert waffle.experiment_is_active(request, 'paused') is False

        # Buckets owned by A still work.
        request = get(bucket=10)
        assert waffle.flag_is_active(request, 'paused_a') is True

    def test_no_valid_candidate_is_explicit(self):
        experiment = Experiment.objects.create(name='empty')
        ExperimentVariant.objects.create(
            experiment=experiment, flag_name='empty_a',
            range_start=0, range_end=50, enabled=False,
        )
        request = get(bucket=10)
        receipt = waffle.get_experiment_receipt(request, 'empty')
        assert receipt.variant is None
        assert receipt.reason == 'no_valid_candidate'
        assert waffle.experiment_is_active(request, 'empty') is False

    def test_missing_experiment_receipt(self):
        request = get(bucket=10)
        receipt = waffle.get_experiment_receipt(request, 'nope')
        assert receipt.variant is None
        assert receipt.reason == 'missing'
        assert waffle.experiment_is_active(request, 'nope') is False

    def test_receipt_records_config_and_branch_on_failure(self):
        request = get(bucket=70)
        waffle.flag_is_active(request, 'flag_a')
        receipt = waffle.get_experiment_receipt(request, 'demo')
        assert receipt.variants == (
            ('flag_a', '0.0', '20.0', True),
            ('flag_b', '20.0', '45.0', True),
        )
        assert receipt.modified is not None
        assert receipt.reason == 'control'

    def test_independent_flag_not_in_protocol_is_unaffected(self):
        flag_model = waffle.get_waffle_flag_model()
        flag_model.objects.create(name='standalone', everyone=True)
        request = get(bucket=70)
        assert waffle.flag_is_active(request, 'standalone') is True
        assert not hasattr(request, 'waffle_experiments')

    def test_existing_percent_flag_keeps_working(self):
        with override_flag('percented', active=True):
            request = get(bucket=70)
            assert waffle.flag_is_active(request, 'percented') is True

    def test_override_experiment_bucket_testutil(self):
        with override_experiment_bucket(36):
            request = get()
            assert waffle.flag_is_active(request, 'flag_b') is True
        with override_experiment_bucket(70):
            request = get()
            assert waffle.flag_is_active(request, 'flag_b') is False

    def test_deterministic_bucket_per_experiment(self):
        # Without an override, the same identity buckets deterministically
        # but independently per experiment.
        request_one = get()
        request_one.session = type('S', (), {'session_key': 'abc'})()
        request_two = get()
        request_two.session = type('S', (), {'session_key': 'abc'})()
        bucket_one = waffle.models.get_experiment_bucket(request_one, 'demo')
        bucket_two = waffle.models.get_experiment_bucket(request_two, 'demo')
        assert bucket_one == bucket_two
        assert 0 <= bucket_one < 100


class ExperimentValidationTests(TestCase):
    databases = {'default'}

    def setUp(self):
        super().setUp()
        flag_model = waffle.get_waffle_flag_model()
        flag_model.objects.get_or_create(name='flag_a')
        flag_model.objects.get_or_create(name='flag_b')

    def variant(self, flag_name, start, end, enabled=True):
        return ExperimentVariant(
            experiment_id=1, flag_name=flag_name,
            range_start=start, range_end=end, enabled=enabled,
        )

    def test_overlapping_ranges_rejected(self):
        variants = [
            self.variant('flag_a', 0, 30),
            self.variant('flag_b', 20, 45),
        ]
        with self.assertRaises(ValidationError) as ctx:
            validate_experiment_variants(variants)
        assert any('overlapping' in m for m in ctx.exception.messages)

    def test_adjacent_ranges_allowed(self):
        validate_experiment_variants([
            self.variant('flag_a', 0, 20),
            self.variant('flag_b', 20, 45),
        ])

    def test_no_valid_candidate_rejected(self):
        with self.assertRaises(ValidationError) as ctx:
            validate_experiment_variants([])
        assert any('no valid candidate' in m for m in ctx.exception.messages)

        with self.assertRaises(ValidationError) as ctx:
            validate_experiment_variants([
                self.variant('flag_a', 0, 20, enabled=False),
            ])
        assert any('no valid candidate' in m for m in ctx.exception.messages)

    def test_invalid_range_rejected(self):
        with self.assertRaises(ValidationError) as ctx:
            validate_experiment_variants([
                self.variant('flag_a', 20, 20),
                self.variant('flag_b', 20, 45),
            ])
        assert any('invalid range' in m for m in ctx.exception.messages)

    def test_experiment_clean_checks_db_variants(self):
        experiment = make_experiment(b=(10, 45))
        with self.assertRaises(ValidationError):
            experiment.clean()

    def test_missing_flag_dependency_rejected(self):
        variant = ExperimentVariant(
            experiment_id=1, flag_name='ghost',
            range_start=0, range_end=10,
        )
        with self.assertRaises(ValidationError) as ctx:
            variant.clean()
        assert any('does not exist' in m for m in ctx.exception.messages)

    def test_flag_cannot_be_claimed_by_two_experiments(self):
        make_experiment()
        other = Experiment.objects.create(name='other')
        variant = ExperimentVariant(
            experiment=other, flag_name='flag_a',
            range_start=50, range_end=60,
        )
        with self.assertRaises(ValidationError) as ctx:
            variant.clean()
        assert any('already claimed' in m for m in ctx.exception.messages)
