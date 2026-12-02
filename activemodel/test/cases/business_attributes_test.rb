# frozen_string_literal: true

require "cases/helper"

class BusinessAttributesTest < ActiveModel::TestCase
  class Budget
    include ActiveModel::Model
    include ActiveModel::Attributes
    include ActiveModel::Dirty
    include ActiveModel::BusinessAttributes

    attribute :allowance, :integer
    attribute :notes, :string

    alias_attribute :limit, :allowance

    attr_reader :allowance_writes

    def initialize(...)
      @allowance_writes = []
      super
    end

    def allowance=(value)
      @allowance_writes << value
      super
    end

    def save
      changes_applied
    end
  end

  class ReinterpretedBudget < Budget
    attribute :cap, :string
    alias_attribute :cap, :notes
  end

  class PlainBudget
    include ActiveModel::AttributeMethods
    include ActiveModel::BusinessAttributes

    attr_accessor :allowance, :notes
    define_attribute_methods :allowance, :notes
    alias_attribute :limit, :allowance

    def attributes
      { "allowance" => allowance, "notes" => notes }
    end
  end

  setup do
    @budget = Budget.new
  end

  test "ordinary alias readers and writers keep working independently" do
    @budget.limit = 5

    assert_equal 5, @budget.allowance
    assert_equal 5, @budget.limit
    assert_equal 5, @budget.attributes["allowance"]
  end

  test "conflicting aliased values raise with both original names and leave the record untouched" do
    budget = Budget.new(allowance: 1)
    budget.changes_applied
    budget.allowance_writes.clear

    error = assert_raises(ActiveModel::BusinessAttributes::ConflictingAttributes) do
      budget.assign_business_attributes(allowance: "7", limit: 9)
    end

    assert_equal budget, error.record
    conflict = error.conflicts.first
    assert_equal "allowance", conflict[:attribute]
    assert_equal [%w[allowance 7], ["limit", 9]], conflict[:sources].map { |source| [source[:name], source[:value]] }
    assert_includes error.message, '"allowance" ("7")'
    assert_includes error.message, '"limit" (9)'

    assert_equal 1, budget.allowance
    assert_equal [], budget.changed
    assert_equal({}, budget.changes)
    assert_equal [], budget.allowance_writes
    assert_equal({}, budget.business_attribute_assignment)
  end

  test "values are compared after casting with the attribute type" do
    @budget.assign_business_attributes(allowance: "7", limit: "7")

    assert_equal 7, @budget.allowance
    assert_equal [7], @budget.allowance_writes
  end

  test "equivalent aliased values invoke the setter only once" do
    @budget.assign_business_attributes(allowance: "7", limit: 7)

    assert_equal [7], @budget.allowance_writes
    assert_equal ["allowance"], @budget.changed
  end

  test "assigning the current value does not write or register a change" do
    budget = Budget.new(allowance: 7)
    budget.changes_applied
    budget.allowance_writes.clear

    budget.assign_business_attributes(allowance: "7", limit: 7)

    assert_equal [], budget.allowance_writes
    assert_equal [], budget.changed
    assert_equal({}, budget.business_attribute_assignment)
  end

  test "the adopted original name and normalized value are recorded for review" do
    @budget.assign_business_attributes(limit: "7")

    assert_equal(
      { "allowance" => { source: "limit", value: 7 } },
      @budget.business_attribute_assignment
    )

    @budget.save

    assert_equal(
      { "allowance" => { source: "limit", value: 7 } },
      @budget.business_attribute_assignment
    )
  end

  test "groups without any provided name do not produce a change" do
    @budget.assign_business_attributes(notes: "remark")

    assert_equal ["notes"], @budget.changed
    assert_nil @budget.allowance
    assert_equal(["notes"], @budget.business_attribute_assignment.keys)
  end

  test "a failing setter rolls earlier writes and Dirty state back" do
    budget = Class.new(Budget) do
      def notes=(_value)
        raise "notes boom"
      end
    end.new

    error = assert_raises(RuntimeError) do
      budget.assign_business_attributes(allowance: 7, notes: "remark")
    end
    assert_equal "notes boom", error.message
    assert_nil budget.allowance
    assert_equal [], budget.changed
  end

  test "a subclass reinterpreting an alias is not overridden by the parent mapping" do
    budget = ReinterpretedBudget.new

    budget.assign_business_attributes(cap: "hello", allowance: 3)

    assert_equal "hello", budget.notes
    assert_equal 3, budget.allowance
    assert_equal(
      {
        "notes" => { source: "cap", value: "hello" },
        "allowance" => { source: "allowance", value: 3 },
      },
      budget.business_attribute_assignment
    )
  end

  test "plain ActiveModel attribute objects resolve conflicts to the real attribute" do
    budget = PlainBudget.new

    error = assert_raises(ActiveModel::BusinessAttributes::ConflictingAttributes) do
      budget.assign_business_attributes(allowance: 7, limit: 9)
    end

    assert_equal "allowance", error.conflicts.first[:attribute]
    assert_nil budget.allowance
  end

  test "non-hash arguments raise an ArgumentError" do
    assert_raises(ArgumentError) do
      @budget.assign_business_attributes(nil)
    end
  end

  test "an empty payload is a no-op" do
    assert_same @budget, @budget.assign_business_attributes({})
    assert_equal [], @budget.changed
    assert_equal({}, @budget.business_attribute_assignment)
  end

  test "forbidden parameters are rejected like regular mass assignment" do
    parameters = Class.new do
      def permitted?
        false
      end

      def each_pair
      end
    end.new

    assert_raises(ActiveModel::ForbiddenAttributesError) do
      @budget.assign_business_attributes(parameters)
    end
  end

  test "unknown attributes follow the regular missing-writer behavior" do
    assert_raises(ActiveModel::UnknownAttributeError) do
      @budget.assign_business_attributes(unknown: 1)
    end
  end

  test "batch merges two paths to the same object and canonical attribute into one setter call" do
    target = Budget.new(allowance: 1)
    target.changes_applied
    target.allowance_writes.clear

    batch = ActiveModel::BusinessAttributes::Batch.new
    batch.add(target, allowance: "5") # totals path, canonical name
    batch.add(target, limit: 5)       # summary path, aliased name
    batch.apply!

    assert_equal 5, target.allowance
    assert_equal [5], target.allowance_writes
    assert_equal [target], batch.records
  end

  test "a nested conflict still resolves to the real field of the inner object" do
    totals = Budget.new
    summary = Budget.new

    batch = ActiveModel::BusinessAttributes::Batch.new
    batch.add(totals, allowance: 7)
    batch.add(summary, allowance: 7, limit: 9)

    error = assert_raises(ActiveModel::BusinessAttributes::ConflictingAttributes) do
      batch.apply!
    end

    conflict = error.conflicts.first
    assert_equal summary, conflict[:record]
    assert_equal "allowance", conflict[:attribute]
    assert_nil totals.allowance
    assert_nil summary.allowance
    assert_equal [totals, summary], batch.records
  end

  test "batch validates distinct objects separately even when their values match" do
    first = Budget.new(allowance: 1)
    second = Budget.new(allowance: 1)
    first.allowance_writes.clear
    second.allowance_writes.clear

    batch = ActiveModel::BusinessAttributes::Batch.new
    batch.add(first, allowance: 5)
    batch.add(second, limit: 5)
    batch.apply!

    assert_equal [first, second], batch.records
    assert_equal 5, first.allowance
    assert_equal 5, second.allowance
    assert_equal [5], first.allowance_writes
    assert_equal [5], second.allowance_writes
  end

  test "a batch conflict points at the real field and preserves other rows' results" do
    valid_row = Budget.new
    conflicting_row = Budget.new

    batch = ActiveModel::BusinessAttributes::Batch.new
    batch.add(valid_row, notes: "ok")
    batch.add(conflicting_row, allowance: 7, limit: 9)

    error = assert_raises(ActiveModel::BusinessAttributes::ConflictingAttributes) do
      batch.apply!
    end

    assert_equal conflicting_row, error.conflicts.first[:record]
    assert_equal "allowance", error.conflicts.first[:attribute]
    assert_nil valid_row.notes
    assert_nil conflicting_row.allowance
    assert_equal [], valid_row.changed
    assert_equal [], conflicting_row.changed
  end

  test "a later allowance conflict keeps an earlier non-conflicting notes change in the same round" do
    budget = Budget.new(allowance: 1)
    budget.changes_applied

    assert_raises(ActiveModel::BusinessAttributes::ConflictingAttributes) do
      budget.assign_business_attributes(notes: "remark", allowance: 7, limit: 9)
    end

    assert_nil budget.notes
    assert_equal 1, budget.allowance
    assert_equal [], budget.changed
    assert_equal({ "allowance" => [nil, 1] }, budget.previous_changes)
  end

  test "retrying after fixing the conflict produces the normal change history" do
    budget = Budget.new(allowance: 1)
    budget.changes_applied

    assert_raises(ActiveModel::BusinessAttributes::ConflictingAttributes) do
      budget.assign_business_attributes(notes: "remark", allowance: 7, limit: 9)
    end

    budget.assign_business_attributes(notes: "remark", allowance: 7, limit: 7)

    assert_equal "remark", budget.notes
    assert_equal 7, budget.allowance
    assert_equal(
      { "allowance" => [1, 7], "notes" => [nil, "remark"] },
      budget.changes
    )
  end
end
