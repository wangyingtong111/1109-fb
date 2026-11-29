"""
Tests for partial acceptance of bulk submissions, via
`ListSerializer.save_partial()`.
"""
import pytest
from django.db import models
from django.test import TestCase

from rest_framework import serializers, status
from rest_framework.exceptions import ErrorDetail, ValidationError
from rest_framework.settings import api_settings


class Enrollment(models.Model):
    code = models.CharField(max_length=10, unique=True)
    quantity = models.IntegerField()
    note = models.CharField(max_length=20, default='')


class EnrollmentListSerializer(serializers.ListSerializer):
    partial_key_field = 'line'
    partial_unique_fields = ('code',)


class EnrollmentSerializer(serializers.ModelSerializer):
    # `line` is the client-supplied line identifier. It is reported back
    # in the per-item results, but is not part of the saved record.
    line = serializers.CharField(write_only=True)
    # Declared explicitly so that no `UniqueValidator` is added. Conflicts
    # are reported by `save_partial()` as `409` results instead.
    code = serializers.CharField(max_length=10)

    class Meta:
        model = Enrollment
        fields = ['line', 'code', 'quantity', 'note']
        list_serializer_class = EnrollmentListSerializer

    def create(self, validated_data):
        validated_data.pop('line')
        return super().create(validated_data)


def submission():
    return [
        {'line': 'L1', 'code': 'A', 'quantity': 3},
        {'line': 'L2', 'code': 'B', 'quantity': 'lots'},
        {'line': 'L3', 'code': 'DUP', 'quantity': 1},
        {'line': 'L4', 'code': 'DUP', 'quantity': 2},
    ]


class PartialAcceptanceTests(TestCase):
    def test_mixed_submission(self):
        serializer = EnrollmentSerializer(data=submission(), many=True)
        results = serializer.save_partial()

        # One result per submitted line, in submission order, each
        # addressable by the line identifier from the request.
        assert [result['line'] for result in results] == ['L1', 'L2', 'L3', 'L4']
        by_line = {result['line']: result for result in results}

        # The valid item is saved.
        assert by_line['L1']['status'] == status.HTTP_201_CREATED
        assert by_line['L1']['data']['code'] == 'A'
        assert by_line['L1']['data']['quantity'] == 3

        # The invalid item returns the original field errors.
        assert by_line['L2']['status'] == status.HTTP_400_BAD_REQUEST
        assert by_line['L2']['errors'] == {
            'quantity': [
                ErrorDetail('A valid integer is required.', code='invalid')
            ]
        }

        # Both items reusing the same business identifier conflict, and
        # neither of them is saved.
        assert by_line['L3']['status'] == status.HTTP_409_CONFLICT
        assert by_line['L4']['status'] == status.HTTP_409_CONFLICT
        conflict_errors = by_line['L3']['errors'][api_settings.NON_FIELD_ERRORS_KEY]
        assert conflict_errors[0].code == 'conflict'

        assert list(
            Enrollment.objects.values_list('code', 'quantity')
        ) == [('A', 3)]

    def test_conflict_with_existing_record(self):
        Enrollment.objects.create(code='A', quantity=1)

        data = [{'line': 'L1', 'code': 'A', 'quantity': 3}]
        serializer = EnrollmentSerializer(data=data, many=True)
        results = serializer.save_partial()

        assert results[0]['status'] == status.HTTP_409_CONFLICT
        assert Enrollment.objects.count() == 1
        assert Enrollment.objects.get().quantity == 1

    def test_save_partial_accepts_extra_attributes(self):
        data = [{'line': 'L1', 'code': 'A', 'quantity': 3}]
        serializer = EnrollmentSerializer(data=data, many=True)
        results = serializer.save_partial(note='bulk')

        assert results[0]['status'] == status.HTTP_201_CREATED
        assert Enrollment.objects.get().note == 'bulk'

    def test_missing_line_identifier_falls_back_to_position(self):
        data = [{'code': 'A', 'quantity': 3}]
        serializer = EnrollmentSerializer(data=data, many=True)
        results = serializer.save_partial()

        assert results[0]['line'] == 0
        assert results[0]['status'] == status.HTTP_400_BAD_REQUEST
        assert results[0]['errors'] == {
            'line': [ErrorDetail('This field is required.', code='required')]
        }

    def test_default_bulk_validation_remains_all_or_nothing(self):
        serializer = EnrollmentSerializer(data=submission(), many=True)
        assert serializer.is_valid() is False
        assert set(serializer.errors) == {1}
        assert Enrollment.objects.count() == 0

    def test_default_bulk_save_is_unchanged(self):
        data = [
            {'line': 'L1', 'code': 'A', 'quantity': 3},
            {'line': 'L2', 'code': 'B', 'quantity': 5},
        ]
        serializer = EnrollmentSerializer(data=data, many=True)
        assert serializer.is_valid() is True
        serializer.save()
        assert Enrollment.objects.count() == 2

    def test_save_partial_requires_data(self):
        serializer = EnrollmentSerializer(many=True)
        with pytest.raises(AssertionError):
            serializer.save_partial()

    def test_non_list_submission_raises(self):
        serializer = EnrollmentSerializer(data={'line': 'L1'}, many=True)
        with pytest.raises(ValidationError):
            serializer.save_partial()
