require "helper"

class CandidatesTest < TestCaseClass
  include FriendlyId::Test

  class Airport
    def initialize(code)
      @code = code
    end
    attr_reader :code
    alias_method :to_s, :code
  end

  class City < ActiveRecord::Base
    extend FriendlyId
    friendly_id :slug_candidates, use: :slugged
    alias_attribute :slug_candidates, :name
  end

  def model_class
    City
  end

  def with_instances_of(klass = model_class, &block)
    transaction do
      city1 = klass.create! name: "New York", code: "JFK"
      city2 = klass.create! name: "New York", code: "EWR"
      yield city1, city2
    end
  end
  alias_method :with_instances, :with_instances_of

  test "resolves conflict with candidate" do
    with_instances do |city1, city2|
      assert_equal "new-york", city1.slug
      assert_match(/\Anew-york-([a-z0-9]+-){4}[a-z0-9]+\z/, city2.slug)
    end
  end

  test "accepts candidate as symbol" do
    klass = Class.new model_class do
      def slug_candidates
        :name
      end
    end
    with_instances_of klass do |_, city|
      assert_match(/\Anew-york-([a-z0-9]+-){4}[a-z0-9]+\z/, city.slug)
    end
  end

  test "accepts multiple candidates" do
    klass = Class.new model_class do
      def slug_candidates
        [name, code]
      end
    end
    with_instances_of klass do |_, city|
      assert_equal "ewr", city.slug
    end
  end

  test "ignores blank candidate" do
    klass = Class.new model_class do
      def slug_candidates
        [name, ""]
      end
    end
    with_instances_of klass do |_, city|
      assert_match(/\Anew-york-([a-z0-9]+-){4}[a-z0-9]+\z/, city.slug)
    end
  end

  test "ignores nil candidate" do
    klass = Class.new model_class do
      def slug_candidates
        [name, nil]
      end
    end
    with_instances_of klass do |_, city|
      assert_match(/\Anew-york-([a-z0-9]+-){4}[a-z0-9]+\z/, city.slug)
    end
  end

  test "accepts candidate with nested array" do
    klass = Class.new model_class do
      def slug_candidates
        [name, [name, code]]
      end
    end
    with_instances_of klass do |_, city|
      assert_equal "new-york-ewr", city.slug
    end
  end

  test "accepts candidate with lambda" do
    klass = Class.new City do
      def slug_candidates
        [name, [name, -> { rand 1000 }]]
      end
    end
    with_instances_of klass do |_, city|
      assert_match(/\Anew-york-\d{,3}\z/, city.friendly_id)
    end
  end

  test "accepts candidate with object" do
    klass = Class.new City do
      def slug_candidates
        [name, [name, Airport.new(code)]]
      end
    end
    with_instances_of klass do |_, city|
      assert_equal "new-york-ewr", city.friendly_id
    end
  end

  test "allows to iterate through candidates without passing block" do
    klass = Class.new model_class do
      def slug_candidates
        :name
      end
    end
    with_instances_of klass do |_, city|
      candidates = FriendlyId::Candidates.new(city, city.slug_candidates)
      assert_equal candidates.each, ["new-york"]
    end
  end

  test "iterates through candidates with passed block" do
    klass = Class.new model_class do
      def slug_candidates
        :name
      end
    end
    with_instances_of klass do |_, city|
      collected_candidates = []
      candidates = FriendlyId::Candidates.new(city, city.slug_candidates)
      candidates.each { |candidate| collected_candidates << candidate }
      assert_equal collected_candidates, ["new-york"]
    end
  end

  class CountingProvider
    attr_reader :count, :value

    def initialize(value, &block)
      @value = value
      @block = block
      @count = 0
    end

    def call
      @count += 1
      @block ? @block.call : @value
    end
  end

  test "stops after the first available candidate and leaves the rest unevaluated" do
    city = model_class.new
    title = CountingProvider.new("Case 7")
    aliased = CountingProvider.new("case-7")
    summary = CountingProvider.new("summary") { raise "summary generator must not run" }

    candidates = FriendlyId::Candidates.new(city, title, aliased, summary)
    decision = candidates.decide(->(_slug) { true })
    report = decision.report.entries

    assert_equal "case-7", decision.slug
    assert_equal 1, title.count
    assert_equal 0, aliased.count
    assert_equal 0, summary.count
    assert report.first.selected?
    assert_equal :available, report.first.state
    assert report[1].unevaluated?
    assert report[2].unevaluated?
  end

  test "keeps each source when normalized values collide and only queries availability once" do
    city = model_class.new
    title = CountingProvider.new("Case 7")
    aliased = CountingProvider.new("case-7")
    summary = CountingProvider.new("third path")
    availability_calls = []
    check = ->(slug) do
      availability_calls << slug
      slug != "case-7"
    end

    candidates = FriendlyId::Candidates.new(city, title, aliased, summary)
    decision = candidates.decide(check)
    report = decision.report.entries

    assert_equal "third-path", decision.slug
    assert_equal [1, 1, 1], [title.count, aliased.count, summary.count]
    assert_equal ["case-7", "third-path"], availability_calls
    assert_equal :conflict, report[0].state
    assert_equal :conflict, report[1].state
    assert_equal "case-7", report[0].slug
    assert_equal "case-7", report[1].slug
    refute_same report[0].source, report[1].source
    assert_equal :available, report[2].state
  end

  test "building the report does not invoke another provider or availability check" do
    city = model_class.new
    title = CountingProvider.new("Case 7")
    aliased = CountingProvider.new("case-7")
    check_calls = 0
    check = ->(slug) { check_calls += 1; slug != "case-7" }

    candidates = FriendlyId::Candidates.new(city, title, aliased)
    decision = candidates.decide(check)
    calls_before = [title.count, aliased.count, check_calls]
    decision.report.entries.each(&:to_h)

    assert_equal calls_before, [title.count, aliased.count, check_calls]
  end

  test "shares provider output and normalization across two independent scopes" do
    city = model_class.new
    head = CountingProvider.new("alpha")
    tail = CountingProvider.new("beta")
    other = CountingProvider.new("gamma")
    candidates = FriendlyId::Candidates.new(city, [head, tail], other)

    scope1 = ->(slug) { slug != "alpha-beta" }
    scope2 = ->(_slug) { true }

    first = candidates.preview(scope1).report.entries
    second = candidates.preview(scope2).report.entries

    assert_equal :conflict, first[0].state
    assert_equal :available, first[1].state
    assert_equal :available, second[0].state
    assert_equal :available, second[1].state
    assert_equal 1, head.count
    assert_equal 1, tail.count
  end

  test "distinguishes unevaluated providers from evaluated conflicts in a preview" do
    city = model_class.new
    first = CountingProvider.new("taken")
    second = CountingProvider.new("free")
    candidates = FriendlyId::Candidates.new(city, first, second)

    report = candidates.preview(->(slug) { slug != "taken" }).report.entries

    assert report[0].evaluated?
    assert_equal :conflict, report[0].state
    assert report[1].evaluated?
    assert_equal :available, report[1].state
  end

  test "does not reuse partial output from a provider that raised" do
    city = model_class.new
    attempts = 0
    flaky = CountingProvider.new("ignored") do
      attempts += 1
      raise "boom" if attempts == 1
      "recovered"
    end
    later = CountingProvider.new("later")
    candidates = FriendlyId::Candidates.new(city, flaky, later)

    assert_raises(RuntimeError) { candidates.decide(->(_) { true }) }
    decision = candidates.decide(->(_) { true })

    assert_equal "recovered", decision.slug
    assert_equal 2, attempts
    assert_equal 0, later.count
  end

  test "retries along a confirmed source without re-invoking its provider" do
    city = model_class.new
    stable = CountingProvider.new("stable-name")
    candidates = FriendlyId::Candidates.new(city, stable)

    assert_nil candidates.decide(->(slug) { slug != "stable-name" }).slug
    assert_equal 1, stable.count
    decision = candidates.decide(->(_) { true })

    assert_equal "stable-name", decision.slug
    assert_equal 1, stable.count
  end
end
