"""Tests for the dimensional tolerance acceptance service."""

from __future__ import annotations

import pytest

import pint

from pint.acceptance import (
    AcceptanceService,
    BoundaryPolicy,
    CalibrationError,
    CalibrationProfile,
    CalibrationSegment,
    MeasurementRecord,
    RangeNotGuaranteedError,
    ToleranceInputError,
    ToleranceSpec,
    Verdict,
    accept_record,
    evaluate,
)


@pytest.fixture
def ureg():
    return pint.UnitRegistry()


@pytest.fixture
def svc(ureg):
    return AcceptanceService(ureg)


@pytest.fixture
def window_kw():
    return dict(
        nominal_raw="9 mm",
        allowed_lower_raw="9 mm",
        allowed_upper_raw="10 mm",
    )


@pytest.fixture
def reversing_profile(ureg):
    # Rises on [0, 10] then falls on [10, 20], sharing the test point x = 10.
    return CalibrationProfile(
        name="probe",
        source_unit="mm",
        target_unit="mm",
        registry=ureg,
        segments=(
            CalibrationSegment(0, 10, slope=1.0, intercept=0.0, definition="DEF-A"),
            CalibrationSegment(
                10, 20, slope=-1.0, intercept=20.0, definition="DEF-B"
            ),
        ),
    )


class TestIntervalVerdicts:
    def test_whole_interval_inside_accepts(self, svc, window_kw):
        receipt = svc.inspect(
            lower_raw="9.2 mm", upper_raw="9.8 mm", **window_kw
        )
        assert receipt.verdict is Verdict.ACCEPT
        assert receipt.crossings == ()

    def test_whole_interval_outside_rejects(self, svc, window_kw):
        high = svc.inspect(lower_raw="11 mm", upper_raw="12 mm", **window_kw)
        low = svc.inspect(lower_raw="7 mm", upper_raw="8 mm", **window_kw)
        assert high.verdict is Verdict.REJECT
        assert low.verdict is Verdict.REJECT

    def test_overlapping_interval_goes_to_review(self, svc, window_kw):
        receipt = svc.inspect(
            lower_raw="9 mm", upper_raw="11 mm", **window_kw
        )
        assert receipt.verdict is Verdict.REVIEW
        assert receipt.decision.crossing_summary() == "上端穿越上界"

    def test_straddling_window_is_review_not_reject(self, svc, window_kw):
        receipt = svc.inspect(
            lower_raw="9.5 mm", upper_raw="10.5 mm", **window_kw
        )
        assert receipt.verdict is Verdict.REVIEW

    def test_point_value_path(self, svc, window_kw):
        assert (
            svc.inspect(value_raw="9.5 mm", **window_kw).verdict
            is Verdict.ACCEPT
        )
        assert (
            svc.inspect(value_raw="12 mm", **window_kw).verdict
            is Verdict.REJECT
        )


class TestMixedUnitsAndDisplay:
    def test_tolerance_unit_differs_from_nominal(self, svc):
        # 0.20 cm == 2 mm, so the tolerance-derived window is 9 mm .. 11 mm.
        spec = svc.build_spec("9 mm", upper_tolerance_raw="0.20 cm")
        lower, upper = spec.bounds()
        assert lower.magnitude == pytest.approx(9.0)
        assert upper.magnitude == pytest.approx(11.0)

    def test_headline_review_regardless_of_integer_display(self, svc, window_kw):
        kw = dict(
            upper_tolerance_raw="0.20 cm",
            lower_raw="9 mm",
            upper_raw="11 mm",
            identifier="R1",
        )
        default = svc.inspect(**kw, **window_kw)
        integer = svc.inspect(display_spec=".0f~", **kw, **window_kw)
        assert default.verdict is Verdict.REVIEW
        assert integer.verdict is Verdict.REVIEW
        # Rendering changes the text only, never the stored magnitudes.
        assert "11 mm" in integer.render()
        assert integer.decision.measured_upper.magnitude == pytest.approx(11.0)

    def test_alternate_legal_unit_spelling_same_verdict(self, svc):
        first = svc.inspect(
            "0.9 cm",
            upper_tolerance_raw="2000 um",
            lower_raw="0.9 cm",
            upper_raw="1.0 cm",
            allowed_lower_raw="0.9 cm",
            allowed_upper_raw="1.0 cm",
        )
        second = svc.inspect(
            "9 mm",
            upper_tolerance_raw="2 mm",
            lower_raw="9 mm",
            upper_raw="10 mm",
            allowed_lower_raw="9 mm",
            allowed_upper_raw="10 mm",
        )
        assert first.verdict is second.verdict is Verdict.ACCEPT

    def test_incompatible_unit_reports_field_position(self, svc):
        with pytest.raises(ToleranceInputError) as exc:
            svc.build_spec("9 mm", upper_tolerance_raw="5 kg")
        assert exc.value.field == "tolerance.upper"

    def test_incompatible_lower_unit_reports_its_own_field(self, svc):
        with pytest.raises(ToleranceInputError) as exc:
            svc.build_spec("9 mm", lower_tolerance_raw="3 second")
        assert exc.value.field == "tolerance.lower"

    def test_unknown_unit_does_not_become_missing_tolerance(self, svc):
        with pytest.raises(ToleranceInputError) as exc:
            svc.build_spec("9 mm", upper_tolerance_raw="2 blorp")
        assert exc.value.field == "tolerance.upper"

    def test_exact_zero_tolerance_passes_at_nominal(self, svc):
        receipt = svc.inspect(
            "9 mm",
            upper_tolerance_raw="0",
            lower_tolerance_raw="0",
            value_raw="9 mm",
        )
        assert receipt.verdict is Verdict.ACCEPT
        lower, upper = receipt.decision.spec.bounds()
        assert lower.magnitude == upper.magnitude == pytest.approx(9.0)

    def test_exact_zero_tolerance_rejects_off_nominal(self, svc):
        receipt = svc.inspect(
            "9 mm",
            upper_tolerance_raw="0",
            lower_tolerance_raw="0",
            value_raw="9.01 mm",
        )
        assert receipt.verdict is Verdict.REJECT


class TestAsymmetricTolerance:
    def test_asymmetric_bounds_are_preserved(self, svc):
        spec = svc.build_spec(
            "10 mm", upper_tolerance_raw="0.2 cm", lower_tolerance_raw="0.5 mm"
        )
        lower, upper = spec.bounds()
        assert lower.magnitude == pytest.approx(9.5)
        assert upper.magnitude == pytest.approx(12.0)
        assert spec.upper_tolerance.magnitude != spec.lower_tolerance.magnitude

    def test_negative_tolerance_rejected(self, svc):
        with pytest.raises(ToleranceInputError):
            svc.build_spec("10 mm", upper_tolerance_raw="-1 mm")


class TestBoundaryPolicy:
    @pytest.mark.parametrize(
        "policy,expected",
        [
            (BoundaryPolicy.INCLUSIVE, Verdict.ACCEPT),
            (BoundaryPolicy.EXCLUSIVE, Verdict.REJECT),
        ],
    )
    def test_value_exactly_on_upper_bound(self, svc, window_kw, policy, expected):
        receipt = svc.inspect(
            value_raw="10 mm", policy=policy, **window_kw
        )
        assert receipt.verdict is expected

    def test_exclusive_lower_bound_is_crossing(self, svc, window_kw):
        receipt = svc.inspect(
            value_raw="9 mm",
            policy=BoundaryPolicy.EXCLUSIVE,
            **window_kw,
        )
        assert receipt.verdict is Verdict.REJECT
        assert receipt.decision.crossing_summary() == "下端穿越下界"


class TestLegacyComparison:
    def test_exact_single_value_comparison_still_open(self, svc):
        assert svc.passes_exact("9 mm", "9 mm")
        assert svc.passes_exact("0.9 cm", "9 mm")
        assert not svc.passes_exact("9.1 mm", "9 mm")


class TestRecordAndSpecValidation:
    def test_interval_endpoints_normalised(self, ureg):
        record = MeasurementRecord(
            lower=ureg.Quantity("12 mm"), upper=ureg.Quantity("8 mm")
        )
        assert record.lower.magnitude == pytest.approx(8.0)
        assert record.upper.magnitude == pytest.approx(12.0)

    def test_value_and_interval_are_mutually_exclusive(self, ureg):
        with pytest.raises(ValueError):
            MeasurementRecord(
                value=ureg.Quantity("9 mm"),
                lower=ureg.Quantity("8 mm"),
                upper=ureg.Quantity("10 mm"),
            )

    def test_dimensionality_mismatch_raises(self, ureg):
        spec = ToleranceSpec(nominal=ureg.Quantity("9 mm"))
        record = MeasurementRecord(value=ureg.Quantity("5 kg"))
        with pytest.raises(TypeError):
            evaluate(record, spec)

    def test_bare_number_requires_unit(self, svc):
        with pytest.raises(ToleranceInputError) as exc:
            svc.build_spec(9)
        assert exc.value.field == "nominal"


class TestCalibration:
    def test_interior_peak_captured_across_direction_change(
        self, ureg, reversing_profile
    ):
        lower, upper = reversing_profile.convert_range(
            ureg.Quantity("8 mm"), ureg.Quantity("12 mm")
        )
        # Endpoints alone would give 8 and 8; the junction reaches y = 10.
        assert lower.magnitude == pytest.approx(8.0)
        assert upper.magnitude == pytest.approx(10.0)

    def test_falling_segment_range(self, ureg, reversing_profile):
        lower, upper = reversing_profile.convert_range(
            ureg.Quantity("12 mm"), ureg.Quantity("18 mm")
        )
        assert lower.magnitude == pytest.approx(2.0)
        assert upper.magnitude == pytest.approx(8.0)

    def test_point_conversion_works_inside_domain(self, ureg, reversing_profile):
        point = reversing_profile.convert_point(ureg.Quantity("12 mm"))
        assert point.magnitude == pytest.approx(8.0)

    def test_partial_definition_blocks_range_but_keeps_point(
        self, ureg, reversing_profile
    ):
        with pytest.raises(RangeNotGuaranteedError) as exc:
            reversing_profile.convert_range(
                ureg.Quantity("8 mm"), ureg.Quantity("25 mm")
            )
        assert exc.value.uncovered == (20, 25.0)
        # The point inside the declared domain still converts reliably.
        point = reversing_profile.convert_point(ureg.Quantity("12 mm"))
        assert point.magnitude == pytest.approx(8.0)

    def test_service_raises_for_uncovered_calibrated_range(
        self, svc, reversing_profile
    ):
        with pytest.raises(RangeNotGuaranteedError):
            svc.build_record(
                lower_raw="8 mm",
                upper_raw="25 mm",
                calibration=reversing_profile,
            )

    def test_calibrated_acceptance_full_coverage(self, svc, reversing_profile):
        receipt = svc.inspect(
            "9 mm",
            allowed_lower_raw="8 mm",
            allowed_upper_raw="10 mm",
            lower_raw="8 mm",
            upper_raw="12 mm",
            calibration=reversing_profile,
        )
        assert receipt.verdict is Verdict.ACCEPT

    def test_calibrated_overlap_is_review(self, svc, reversing_profile):
        receipt = svc.inspect(
            "9 mm",
            allowed_lower_raw="8 mm",
            allowed_upper_raw="10 mm",
            lower_raw="8 mm",
            upper_raw="14 mm",
            calibration=reversing_profile,
        )
        assert receipt.verdict is Verdict.REVIEW

    def test_overlapping_segments_rejected(self, ureg):
        with pytest.raises(CalibrationError):
            CalibrationProfile(
                name="bad",
                source_unit="mm",
                target_unit="mm",
                registry=ureg,
                segments=(
                    CalibrationSegment(0, 10, 1.0, 0.0, "A"),
                    CalibrationSegment(5, 15, 1.0, 0.0, "B"),
                ),
            )

    def test_incompatible_calibration_dimensionality(self, ureg):
        with pytest.raises(CalibrationError):
            CalibrationProfile(
                name="bad",
                source_unit="mm",
                target_unit="kg",
                registry=ureg,
                segments=(CalibrationSegment(0, 10, 1.0, 0.0, "A"),),
            )


def test_module_level_helpers(ureg):
    spec = ToleranceSpec(nominal=ureg.Quantity("9 mm"))
    record = MeasurementRecord(value=ureg.Quantity("9 mm"))
    assert accept_record(record, spec) is Verdict.ACCEPT
    decision = evaluate(record, spec)
    assert decision.verdict is Verdict.ACCEPT
