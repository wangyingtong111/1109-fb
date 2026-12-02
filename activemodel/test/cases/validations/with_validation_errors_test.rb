# frozen_string_literal: true

require "cases/helper"

class WithValidationErrorsTest < ActiveModel::TestCase
  class Report
    include ActiveModel::Validations

    attr_accessor :ref, :note

    validate :ref_must_be_present
    validate :schedule_preview
    validate :note_must_be_present, on: :preview

    def ref_must_be_present
      errors.add(:ref, :missing_ref, value: ref) if ref.blank?
    end

    def schedule_preview
      return if validation_context == :preview

      @preview_errors = with_validation_errors do
        valid?(:preview)
      end
    end

    def note_must_be_present
      errors.add(:note, :blank) if note.blank?
    end

    attr_reader :preview_errors
  end

  test "keeps outer errors and returns inner errors as separate results" do
    report = Report.new

    assert_not report.valid?

    assert_equal [:ref], report.errors.attribute_names
    assert report.errors.added?(:ref, :missing_ref, value: nil)

    assert_instance_of ActiveModel::Errors, report.preview_errors
    assert_not_same report.errors, report.preview_errors
    assert_equal [:ref, :note], report.preview_errors.attribute_names
    assert report.preview_errors.added?(:note, :blank)
  end

  test "outer errors keep their full type and options" do
    report = Report.new
    report.valid?

    outer_error = report.errors.where(:ref).first

    assert_instance_of ActiveModel::Error, outer_error
    assert_equal :missing_ref, outer_error.type
    assert_equal({ value: nil }, outer_error.options)
  end

  test "restores the outer errors object when the block returns" do
    report = Report.new
    report.errors.add(:ref, :missing_ref)
    outer_errors = report.errors

    inner_errors = report.with_validation_errors do |errors|
      assert_same errors, report.errors
      errors.add(:note, :blank)
    end

    assert_same outer_errors, report.errors
    assert_equal [:ref], report.errors.attribute_names
    assert_equal [:note], inner_errors.attribute_names
  end

  test "restores the outer errors object even when the block raises" do
    report = Report.new
    report.errors.add(:ref, :missing_ref)
    outer_errors = report.errors

    assert_raises(RuntimeError) do
      report.with_validation_errors do |errors|
        errors.add(:note, :blank)
        raise "boom"
      end
    end

    assert_same outer_errors, report.errors
    assert_equal [:ref], report.errors.attribute_names
  end

  test "restores the outer validation context after an inner validation" do
    report = Report.new
    observed = []

    report.with_validation_errors do
      report.valid?(:preview)
      observed << report.validation_context
    end

    assert_nil report.validation_context
    assert_nil observed.first
  end

  test "restores scope and context through nested stages" do
    report = Report.new
    report.errors.add(:ref, :missing_ref)
    outer_object_id = report.errors.object_id
    seen = []

    first = report.with_validation_errors do
      report.errors.add(:ref, "first")
      first_object_id = report.errors.object_id

      second = report.with_validation_errors do
        report.errors.add(:note, "second")
        seen << [:second, report.errors.object_id]
      end

      seen << [:first, report.errors.object_id]
      assert_equal first_object_id, report.errors.object_id
      second
    end

    seen << [:outer, report.errors.object_id]

    assert_equal 3, seen.map { |stage, object_id| object_id }.uniq.size
    assert_equal :second, seen[0][0]
    assert_equal :first, seen[1][0]
    assert_equal :outer, seen[2][0]
    assert_not_equal seen[0][1], outer_object_id
    assert_not_equal seen[0][1], seen[1][1]
    assert_not_equal seen[1][1], outer_object_id
    assert_equal seen[2][1], outer_object_id
    assert_equal 1, first.size
    assert_equal [:ref], report.errors.attribute_names
  end

  test "plain string errors from legacy components keep working" do
    report = Report.new
    report.errors.add(:base, "outer plain message")

    inner_errors = report.with_validation_errors do |errors|
      errors.add(:base, "inner plain message")
    end

    assert_equal ["outer plain message"], report.errors[:base]
    assert_equal ["inner plain message"], inner_errors[:base]
  end

  test "the next independent validation only reflects the latest state" do
    report = Report.new
    report.valid?

    report.ref = "R-1"
    report.note = "N-1"

    assert report.valid?
    assert report.errors.empty?
  end

  test "merge: true copies inner errors back without changing their type" do
    report = Report.new

    inner_errors = report.with_validation_errors(merge: true) do |errors|
      errors.add(:ref, :missing_ref, value: nil)
      errors.add(:note, :blank)
    end

    assert_equal [:ref, :note], report.errors.attribute_names
    assert report.errors.added?(:ref, :missing_ref, value: nil)
    assert report.errors.added?(:note, :blank)
    assert_equal 2, inner_errors.size
  end

  test "merge defaults to false" do
    report = Report.new

    report.with_validation_errors do |errors|
      errors.add(:note, :blank)
    end

    assert report.errors.empty?
  end

  test "requires a block" do
    report = Report.new

    error = assert_raises(ArgumentError) do
      report.with_validation_errors
    end
    assert_equal "a block is required", error.message
  end
end
