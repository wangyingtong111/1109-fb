# frozen_string_literal: true

# Standalone test for the settings lineage feature. It intentionally does not
# use test_helper.rb because that helper pulls in ActiveSupport, which is not
# part of the vendored runtime.
$LOAD_PATH.unshift File.expand_path('../lib', __dir__)

require 'minitest/autorun'
require 'rack/test'
require 'sinatra/base'

class SettingsLineageTest < Minitest::Test
  include Rack::Test::Methods

  def new_app(base = Sinatra::Base, &block)
    Sinatra.new(base, &block)
  end

  def app
    @app
  end

  def get_permitted(path)
    get(path, {}, { 'HTTP_HOST' => 'localhost' })
  end

  # --- basic inheritance without disturbing the existing set semantics ----

  def test_set_scalar_behaves_as_before
    parent = new_app { set :threshold, 5 }
    assert_equal 5, parent.threshold

    child = new_app(parent)
    assert_equal 5, child.threshold

    child.set :threshold, 9
    assert_equal 9, child.threshold
    assert_equal 5, parent.threshold
  end

  def test_proc_settings_are_lazily_evaluated
    app = new_app { set :computed, proc { 1 + 2 } }
    assert_equal 3, app.computed
    assert_equal 3, app.effective_settings[:computed]
  end

  def test_hash_settings_still_merge
    parent = new_app { set :cfg, a: 1 }
    child = new_app(parent) { set :cfg, b: 2 }
    assert_equal({ a: 1, b: 2 }, child.cfg)
    assert_equal({ a: 1 }, parent.cfg)
  end

  # --- the approval station workflow ---------------------------------------

  def test_child_adds_stage_without_changing_parent_or_siblings
    parent = new_app { set :plan, %w[draft] }
    child_a = new_app(parent)
    child_b = new_app(parent)

    child_a.set :plan, child_a.plan + %w[review]

    assert_equal %w[draft review], child_a.plan
    assert_equal %w[draft], parent.plan
    assert_equal %w[draft], child_b.plan
  end

  def test_default_decision_does_not_borrow_a_child_override
    parent = new_app { set :plan, %w[draft] }
    child = new_app(parent)
    child.set :plan, child.plan + %w[review]

    fresh = new_app(parent)
    assert_equal %w[draft], fresh.plan
    assert_equal %w[draft], parent.effective_settings[:plan]
  end

  # --- explicit inheritance contract --------------------------------------

  def test_inheriting_child_adopts_parent_update_on_next_establishment
    parent = new_app { set :plan, %w[draft] }
    child = new_app(parent)

    parent.set :plan, %w[draft approve]
    assert_equal %w[draft], child.plan, 'already established child is untouched'

    child.establish_lineage!
    assert_equal %w[draft approve], child.plan
  end

  def test_frozen_child_is_isolated_from_parent_updates
    parent = new_app { set :plan, %w[draft] }
    child = new_app(parent)
    child.freeze_lineage!

    parent.set :plan, %w[draft approve]
    child.establish_lineage!

    assert child.frozen_lineage?
    assert_equal %w[draft], child.plan
  end

  def test_frozen_child_keeps_its_own_override
    parent = new_app { set :plan, %w[draft] }
    child = new_app(parent)
    child.set :plan, %w[draft review]
    child.freeze_lineage!

    parent.set :plan, %w[draft approve]
    child.establish_lineage!

    assert_equal %w[draft review], child.plan
  end

  # --- revisions and historical review -------------------------------------

  def test_published_revision_records_settings_at_that_time
    parent = new_app { set :plan, %w[draft] }
    revision = parent.publish!

    parent.set :plan, %w[draft approve]

    assert_equal %w[draft], parent.setting_at(revision.number, :plan)
    assert_equal %w[draft approve], parent.plan
  end

  def test_revisions_are_immutable
    app = new_app { set :plan, %w[draft] }
    revision = app.publish!

    assert revision.values.frozen?
    assert_raises(FrozenError) { revision.values[:plan] = [] }
    refute_same revision.to_h, revision.values
  end

  def test_nested_revision_values_are_deeply_frozen
    app = new_app do
      set :plan, %w[draft]
      set :cfg, stages: %w[a b]
    end
    revision = app.publish!

    assert_raises(FrozenError) { revision[:plan] << :x }
    assert_raises(FrozenError) { revision[:cfg][:stages] << :c }

    app.set :plan, %w[draft review]
    assert_equal %w[draft], revision[:plan]
  end

  def test_freeze_publishes_a_revision_used_by_earlier_decisions
    parent = new_app { set :plan, %w[draft] }
    child = new_app(parent)
    child.freeze_lineage!
    decision_revision = child.lineage_freeze_revision

    parent.set :plan, %w[draft approve]

    assert_equal %w[draft], child.setting_at(decision_revision.number, :plan)
  end

  def test_detached_child_can_publish_its_own_revision
    parent = new_app { set :plan, %w[draft] }
    child = new_app(parent)
    child.freeze_lineage!

    child.set :plan, %w[draft regional]
    child_revision = child.publish!

    assert_equal %w[draft regional], child.setting_at(child_revision.number, :plan)
    assert_equal %w[draft], parent.plan
  end

  # --- request-scoped snapshots --------------------------------------------

  def test_request_snapshot_is_stable_against_mid_request_parent_change
    parent = new_app { set :plan, %w[draft] }
    observed = nil
    parent.get('/') do
      observed = setting(:plan)
      parent.set :plan, %w[draft approve]
      "plan=#{setting(:plan).join(',')}"
    end
    @app = parent

    get_permitted '/'

    assert_equal %w[draft], observed
    assert_equal 'plan=draft', last_response.body
    assert_equal %w[draft approve], parent.plan
  end

  def test_lazy_parent_setting_cannot_swap_plan_mid_request
    switch = { value: 'first-half' }
    parent = new_app { set :phase, proc { switch[:value] } }
    seen = []
    parent.get('/') do
      seen << setting(:phase)
      switch[:value] = 'second-half'
      seen << setting(:phase)
      'ok'
    end
    @app = parent

    get_permitted '/'

    assert_equal %w[first-half first-half], seen
  end

  def test_only_routes_relying_on_a_setting_see_the_override
    parent = new_app { set :plan, %w[draft] }
    child = new_app(parent)
    child.freeze_lineage!
    child.set :plan, %w[draft review]
    parent.get('/stages') { setting(:plan).join(',') }
    child.get('/stages') { setting(:plan).join(',') }

    child_session = Rack::Test::Session.new(Rack::MockSession.new(child))
    parent_session = Rack::Test::Session.new(Rack::MockSession.new(parent))

    child_session.get('/stages', {}, 'HTTP_HOST' => 'localhost')
    assert_equal 'draft,review', child_session.last_response.body

    parent_session.get('/stages', {}, 'HTTP_HOST' => 'localhost')
    assert_equal 'draft', parent_session.last_response.body
  end

  # --- discarding overrides ------------------------------------------------

  def test_discard_override_restores_inherited_value
    parent = new_app { set :plan, %w[draft] }
    child = new_app(parent)
    child.set :plan, %w[draft review]

    child.discard_override(:plan)

    assert_equal %w[draft], child.plan
    refute child.local_override?(:plan)
    assert_equal %w[draft], parent.plan
  end

  def test_discard_override_removes_setting_without_inherited_default
    app = new_app { set :custom, 42 }
    app.discard_override(:custom)

    refute app.respond_to?(:custom)
    refute app.local_override?(:custom)
  end

  def test_discard_override_restores_built_in_default
    app = new_app { set :port, 9999 }
    assert_equal 9999, app.port

    app.discard_override(:port)

    assert_equal 4567, app.port

    app.set :port, 3000
    assert_equal 3000, app.port
  end

  def test_discarding_child_override_does_not_touch_parent_or_other_revisions
    parent = new_app { set :plan, %w[draft] }
    parent_revision = parent.publish!
    child = new_app(parent)
    child.set :plan, %w[draft review]

    child.discard_override(:plan)

    assert_equal %w[draft], parent.plan
    assert_equal %w[draft], parent.setting_at(parent_revision.number, :plan)
  end

  def test_establishment_keeps_purely_local_overrides
    parent = new_app { set :plan, %w[draft] }
    child = new_app(parent)
    child.set :region, 'north'

    parent.set :plan, %w[draft approve]
    child.establish_lineage!

    assert_equal %w[draft approve], child.plan
    assert_equal 'north', child.region
  end

  def test_frozen_child_reapplies_its_override_on_establishment
    parent = new_app { set :plan, %w[draft] }
    child = new_app(parent)
    child.set :plan, %w[draft review]
    child.freeze_lineage!

    parent.set :plan, %w[draft approve]
    child.establish_lineage!

    assert_equal %w[draft review], child.plan
  end

  def test_nested_lineages_reestablish_independently
    root = new_app { set :plan, %w[draft] }
    mid = new_app(root) { set :plan, plan + %w[mid] }
    leaf = new_app(mid)

    assert_equal %w[draft mid], leaf.plan
    root.set :plan, %w[draft root2]
    mid.establish_lineage!
    assert_equal %w[draft root2], mid.plan
    assert_equal %w[draft mid], leaf.plan

    leaf.establish_lineage!
    assert_equal %w[draft root2], leaf.plan
  end
end
