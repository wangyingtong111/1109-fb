# Standalone verification harness for the organizer step/condition/dependency
# feature. The project's canonical suite uses RSpec (see spec/), but RSpec is
# not installed in this offline environment, so this harness runs on Minitest
# from the Ruby standard library:
#
#   ruby -Ilib verification/organizer_flow_test.rb

require "minitest/autorun"
require "interactor"

class OrganizerFlowTest < Minitest::Test
  def build_interactor(name, &block)
    Class.new.send(:include, Interactor).tap do |interactor|
      interactor.define_singleton_method(:name) { name }
      interactor.class_eval(&block) if block
    end
  end

  def recording_interactor(name)
    build_interactor(name) do
      define_method(:call) { context.log << name }
      define_method(:rollback) { context.log << :"rb_#{name}" }
    end
  end

  def new_context
    Interactor::Context.new(log: [])
  end

  def test_legacy_list_runs_in_order_and_tracks_status
    one = recording_interactor(:One)
    two = recording_interactor(:Two)
    organizer = Class.new.send(:include, Interactor::Organizer)
    organizer.organize(one, two)

    context = new_context
    organizer.call(context)

    assert_equal [:One, :Two], context.log
    assert_equal [:One, :Two], context.step_order
    assert_equal :success, context.step_status(:One)
    assert_equal :success, context.step_status(:Two)
  end

  def test_legacy_list_rolls_back_in_reverse_order
    one = recording_interactor(:One)
    two = recording_interactor(:Two)
    boom = build_interactor(:Boom) { define_method(:call) { context.fail! } }
    organizer = Class.new.send(:include, Interactor::Organizer)
    organizer.organize(one, two, boom)

    context = new_context
    assert_raises(Interactor::Failure) { organizer.call!(context) }

    assert_equal [:One, :Two, :rb_Two, :rb_One], context.log
  end

  def test_same_class_can_appear_twice_in_a_legacy_list
    repeated = recording_interactor(:Repeated)
    organizer = Class.new.send(:include, Interactor::Organizer)
    organizer.organize(repeated, repeated)

    context = new_context
    organizer.call(context)

    assert_equal [:Repeated, :Repeated], context.log
    assert_equal [:Repeated, :Repeated_2], organizer.organized.map(&:name)
  end

  def guarantee_organizer(register_guarantee, calculate_limit, rate_applicant)
    Class.new.send(:include, Interactor::Organizer).tap do |organizer|
      organizer.step register_guarantee, name: :guarantee,
        if: ->(ctx) { ctx.guarantee_enabled }
      organizer.step calculate_limit, name: :limit, requires: :guarantee
      organizer.step rate_applicant, name: :rating
    end
  end

  def test_guarantee_disabled_skips_registration_limit_but_keeps_rating
    register_guarantee = recording_interactor(:RegisterGuarantee)
    calculate_limit = recording_interactor(:CalculateLimit)
    rate_applicant = recording_interactor(:RateApplicant)
    organizer = guarantee_organizer(
      register_guarantee, calculate_limit, rate_applicant
    )

    context = new_context
    context.guarantee_enabled = false
    context.guarantee = :stale_legacy_value
    organizer.call(context)

    assert_equal [:RateApplicant], context.log
    assert_equal :skipped_condition, context.step_status(:guarantee)
    assert_equal :skipped_dependency, context.step_status(:limit)
    assert_equal :success, context.step_status(:rating)
    assert_equal [:rating], context.step_order
    assert context.step_skipped_for_condition?(:guarantee)
    assert context.step_skipped_for_dependency?(:limit)
  end

  def test_stale_same_named_context_field_does_not_satisfy_dependency
    register_guarantee = recording_interactor(:RegisterGuarantee)
    calculate_limit = recording_interactor(:CalculateLimit)
    rate_applicant = recording_interactor(:RateApplicant)
    organizer = guarantee_organizer(
      register_guarantee, calculate_limit, rate_applicant
    )

    context = new_context
    context.guarantee_enabled = false
    context.guarantee = :present_anyway
    organizer.call(context)

    assert_equal :skipped_dependency, context.step_status(:limit)
    refute context.respond_to?(:CalculateLimit) || context.log.include?(:CalculateLimit)
  end

  def test_guarantee_enabled_runs_full_chain
    register_guarantee = recording_interactor(:RegisterGuarantee)
    calculate_limit = recording_interactor(:CalculateLimit)
    rate_applicant = recording_interactor(:RateApplicant)
    organizer = guarantee_organizer(
      register_guarantee, calculate_limit, rate_applicant
    )

    context = new_context
    context.guarantee_enabled = true
    organizer.call(context)

    assert_equal(
      [:RegisterGuarantee, :CalculateLimit, :RateApplicant], context.log
    )
    assert_equal [:guarantee, :limit, :rating], context.step_order
    %i[guarantee limit rating].each do |name|
      assert_equal :success, context.step_status(name)
    end
  end

  def test_same_class_under_two_names_is_resolved_per_declaration
    guarantee = recording_interactor(:Guarantee)
    limit = recording_interactor(:Limit)
    organizer = Class.new.send(:include, Interactor::Organizer)
    organizer.step guarantee, name: :g1, if: ->(ctx) { false }
    organizer.step guarantee, name: :g2
    organizer.step limit, name: :limit, requires: :g2

    context = new_context
    organizer.call(context)

    assert_equal :skipped_condition, context.step_status(:g1)
    assert_equal :success, context.step_status(:g2)
    assert_equal :success, context.step_status(:limit)
    assert_equal [:Guarantee, :Limit], context.log
    assert_equal [:g2, :limit], context.step_order
  end

  def test_failed_dependency_marks_dependent_skipped
    prerequisite = build_interactor(:Prerequisite) do
      define_method(:call) { context.fail! }
    end
    dependent = recording_interactor(:Dependent)
    organizer = Class.new.send(:include, Interactor::Organizer)
    organizer.step prerequisite, name: :pre
    organizer.step dependent, name: :dep, requires: :pre

    context = new_context
    assert_raises(Interactor::Failure) { organizer.call!(context) }

    assert_equal :failed, context.step_status(:pre)
    assert_nil context.step_status(:dep)
    assert_equal [:pre], context.step_order
  end

  def test_actual_failure_records_status_and_preserves_fail_fast_with_rollback
    rating = recording_interactor(:Rating)
    boom = build_interactor(:Boom) do
      define_method(:call) do
        context.log << :Boom
        context.fail!(error: "boom")
      end
      define_method(:rollback) { context.log << :rb_Boom }
    end
    unrelated = recording_interactor(:Unrelated)
    organizer = Class.new.send(:include, Interactor::Organizer)
    organizer.step rating, name: :rating
    organizer.step boom, name: :boom
    organizer.step unrelated, name: :unrelated

    context = new_context
    assert_raises(Interactor::Failure) { organizer.call!(context) }

    assert_equal :success, context.step_status(:rating)
    assert_equal :failed, context.step_status(:boom)
    assert_nil context.step_status(:unrelated)
    assert_equal [:rating, :boom], context.step_order
    assert_equal [:Rating, :Boom, :rb_Rating], context.log
    assert context.failure?
  end

  def test_missing_dependency_is_named_and_blocks_business_calls
    safe = build_interactor(:Safe) do
      define_method(:call) { context.business_ran = true }
    end
    organizer = Class.new.send(:include, Interactor::Organizer)
    organizer.step safe, name: :alpha, requires: :ghost

    context = new_context
    error = assert_raises(Interactor::MissingDependency) {
      organizer.call(context)
    }

    assert_match(/:alpha/, error.message)
    assert_match(/:ghost/, error.message)
    assert_nil context.business_ran
  end

  def test_cycle_is_named_and_blocks_business_calls
    safe = build_interactor(:Safe) do
      define_method(:call) { context.business_ran = true }
    end
    organizer = Class.new.send(:include, Interactor::Organizer)
    organizer.step safe, name: :one, requires: :three
    organizer.step safe, name: :two, requires: :one
    organizer.step safe, name: :three, requires: :two

    context = new_context
    error = assert_raises(Interactor::CircularDependency) {
      organizer.call(context)
    }

    assert_match(/:one.*:three.*:two.*:one/, error.message)
    assert_nil context.business_ran
  end

  def test_self_dependency_is_a_cycle
    safe = recording_interactor(:Safe)
    organizer = Class.new.send(:include, Interactor::Organizer)
    organizer.step safe, name: :solo, requires: :solo

    assert_raises(Interactor::CircularDependency) {
      organizer.call(new_context)
    }
  end

  def test_duplicate_explicit_name_is_rejected
    safe = recording_interactor(:Safe)
    organizer = Class.new.send(:include, Interactor::Organizer)
    organizer.step safe, name: :dup
    organizer.step safe, name: :dup

    error = assert_raises(Interactor::DuplicateDeclaration) {
      organizer.call(new_context)
    }
    assert_match(/:dup/, error.message)
  end

  def test_topological_order_runs_dependencies_first
    first = recording_interactor(:First)
    second = recording_interactor(:Second)
    organizer = Class.new.send(:include, Interactor::Organizer)
    organizer.step first, name: :first, requires: :second
    organizer.step second, name: :second

    context = new_context
    organizer.call(context)

    assert_equal [:second, :first], context.step_order
  end

  def test_step_results_expose_interactor_and_requirements
    one = recording_interactor(:One)
    two = recording_interactor(:Two)
    organizer = Class.new.send(:include, Interactor::Organizer)
    organizer.step one, name: :one
    organizer.step two, name: :two, requires: :one

    context = new_context
    organizer.call(context)

    result = context.step_results[:two]
    assert_equal :success, result[:status]
    assert_equal two, result[:interactor]
    assert_equal [:one], result[:requires]
  end
end
