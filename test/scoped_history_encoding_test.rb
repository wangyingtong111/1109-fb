require "helper"
require "json"

class Artifact < ActiveRecord::Base
  extend FriendlyId
  friendly_id :name, use: [:scoped, :history], scope: [:team, :locale]
end

class ScopedHistoryEncodingTest < TestCaseClass
  include FriendlyId::Test

  test "serializes nil and empty string scope values to distinct encodings" do
    transaction do
      undecided = Artifact.new name: "desk", team: nil, locale: "en"
      defaulted = Artifact.new name: "desk", team: "", locale: "en"

      assert_equal %([["locale","en"],["team",null]]), undecided.serialized_scope
      assert_equal %([["locale","en"],["team",""]]), defaulted.serialized_scope
      refute_equal undecided.serialized_scope, defaulted.serialized_scope

      # Both collapse to the same string in the legacy format, which is why
      # legacy records can not always be attributed to their original grouping.
      assert_equal "locale:en,team:", undecided.legacy_serialized_scope
      assert_equal undecided.legacy_serialized_scope, defaulted.legacy_serialized_scope

      assert_equal [undecided.serialized_scope, "locale:en,team:"], undecided.possible_serialized_scopes
    end
  end

  test "keeps separators and non-ASCII text literal in the serialized scope" do
    transaction do
      record = Artifact.create! name: "desk", team: "中文,队:甲", locale: "zh"
      expected = JSON.generate([["locale", "zh"], ["team", "中文,队:甲"]])

      assert_equal expected, record.serialized_scope
      assert_equal expected, record.slugs.first.scope
      assert_equal [["locale", "zh"], ["team", "中文,队:甲"]], JSON.parse(record.slugs.first.scope)
      assert_equal record, Artifact.where(team: "中文,队:甲", locale: "zh").friendly.find("desk")
    end
  end

  test "does not conflate field combinations that collide in the legacy format" do
    transaction do
      first = Artifact.new name: "desk", locale: "a", team: "b,team:c"
      second = Artifact.new name: "desk", locale: "a,team:b", team: "c"

      assert_equal first.legacy_serialized_scope, second.legacy_serialized_scope
      refute_equal first.serialized_scope, second.serialized_scope

      first.save!
      second.save!
      assert_equal "desk", first.slug
      assert_equal "desk", second.slug
    end
  end

  test "allows equal slugs for undecided and default groupings and finds each by old links" do
    transaction do
      undecided = Artifact.create! name: "desk", team: nil, locale: "en"
      defaulted = Artifact.create! name: "desk", team: "", locale: "en"

      # The undecided grouping is not treated as occupied by the default one.
      assert_equal "desk", undecided.slug
      assert_equal "desk", defaulted.slug
      refute_equal undecided.slugs.first.scope, defaulted.slugs.first.scope

      undecided.name = "desk 2"
      undecided.slug = nil
      undecided.save!

      assert_equal undecided, Artifact.where(team: nil, locale: "en").friendly.find("desk")
      assert_equal defaulted, Artifact.where(team: "", locale: "en").friendly.find("desk")
    end
  end

  test "considers legacy-serialized history when checking for conflicts" do
    transaction do
      record = Artifact.create! name: "desk", team: nil, locale: "en"
      record.slugs.first.update!(scope: "locale:en,team:")

      same_grouping = Artifact.create! name: "desk", team: nil, locale: "en"
      assert_match(/desk-.+/, same_grouping.slug)

      # The legacy row can not be attributed to nil or "" with certainty, so
      # it conservatively conflicts with both rather than hiding the ambiguity.
      other_grouping = Artifact.create! name: "desk", team: "", locale: "en"
      assert_match(/desk-.+/, other_grouping.slug)
    end
  end

  test "lazily rewrites the latest legacy history record without breaking old links" do
    transaction do
      record = Artifact.create! name: "desk", team: nil, locale: "en"
      record.slugs.first.update!(scope: "locale:en,team:")

      record.active = true
      assert_difference -> { FriendlyId::Slug.count }, 0 do
        record.save!
      end

      assert_equal %([["locale","en"],["team",null]]), record.slugs.reload.first.scope
      assert_equal record, Artifact.where(team: nil, locale: "en").friendly.find("desk")
    end
  end

  test "keeps previous history locatable after the grouping changes" do
    transaction do
      record = Artifact.create! name: "desk", team: "alpha", locale: "en"
      record.update! team: "beta"
      record.update! name: "gavel", slug: nil

      assert_equal "gavel", record.slug
      assert_equal [
        %([["locale","en"],["team","alpha"]]),
        %([["locale","en"],["team","beta"]]),
        %([["locale","en"],["team","beta"]])
      ], record.slugs.reload.map(&:scope).sort

      assert_equal record, Artifact.friendly.find("desk")
      assert_equal record, Artifact.where(team: "beta", locale: "en").friendly.find("desk")
    end
  end

  def assert_difference(expression, difference, &block)
    before = instance_exec(&expression)
    block.call
    after = instance_exec(&expression)
    assert_equal before + difference, after
  end
end
