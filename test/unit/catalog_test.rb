# encoding: utf-8
require 'test_helper'

class CatalogVersionBindingTest < GeocoderTestCase
  def setup
    super
    Geocoder::Catalog.reset!
    Geocoder::Lookup::Test.reset
    Geocoder.configure(lookup: :test, ip_lookup: :test, units: :km, cache: nil)
  end

  def teardown
    Geocoder::Catalog.reset!
    Geocoder::Lookup::Test.reset
  end

  ##
  # The decisive acceptance sequence: V1 Plaza [3,4] reused twice (one
  # underlying read), V2 Plaza [5,6] fetched once, then V1 still [3,4].
  #
  def test_critical_plaza_sequence_is_bound_by_catalog_version
    Geocoder.configure(lookup: :test)
    lookup = Geocoder::Lookup.get(:test)
    reads = [0]
    lookup.define_singleton_method(:results) do |query|
      reads[0] += 1
      super(query)
    end

    begin
      stub_plaza([3, 4])
      assert_equal [3, 4], plaza_via_block('v1')
      stub_plaza([3, 4])
      assert_equal [3, 4], plaza_via_block('v1')
      assert_equal 1, reads[0]

      stub_plaza([5, 6])
      assert_equal [5, 6], plaza_via_block('v2')
      assert_equal 2, reads[0]

      stub_plaza([3, 4])
      assert_equal [3, 4], plaza_via_block('v1')
      assert_equal 2, reads[0]
    ensure
      lookup.singleton_class.send(:remove_method, :results)
    end
  end

  def test_per_call_version_option_and_legacy_path
    Geocoder::Lookup::Test.add_stub('Plaza', [{'coordinates' => [3, 4]}])

    assert_equal [3, 4], Geocoder.coordinates('Plaza', catalog_version: 'v1')
    assert_equal [3, 4], Geocoder.coordinates('Plaza', catalog_version: 'v1')

    legacy_query = Geocoder::Query.new('Plaza')
    bound_query = Geocoder::Query.new('Plaza', catalog_version: 'v1')

    assert_nil legacy_query.catalog_binding
    assert_equal 'v1', bound_query.catalog_binding.version

    key_lookup = Geocoder::Lookup.get(:nominatim)
    legacy_key = key_lookup.send(:cache_key, legacy_query)
    bound_key = key_lookup.send(:cache_key, bound_query)
    assert_false legacy_key.include?(Geocoder::Catalog::KEY_SEPARATOR)
    assert bound_key.include?(Geocoder::Catalog::KEY_SEPARATOR)
    assert bound_key.include?('v=v1')
    assert_equal bound_key,
      Geocoder::Catalog.with_binding(bound_key, bound_query.catalog_binding)
  end

  def test_unversioned_external_lookups_keep_original_cache_key
    Geocoder.configure(lookup: :nominatim)
    query = Geocoder::Query.new('Madison Square Garden')
    key = Geocoder::Lookup.get(:nominatim).send(:cache_key, query)
    assert_false key.include?(Geocoder::Catalog::KEY_SEPARATOR)
    assert key.include?('nominatim')
  end

  def test_multiple_candidates_are_each_verifiable_with_provenance
    hall = [
      { 'id' => 'hall-north', 'name' => 'Hall', 'coordinates' => [10, 10], 'segment' => 'North' },
      { 'id' => 'hall-south', 'name' => 'Hall', 'coordinates' => [20, 20], 'segment' => 'South' }
    ]
    binding = Geocoder::Catalog::Binding.new(directory: 'regions', version: 'v1', source: 'test')
    reads = 0
    results = Geocoder::Catalog.execute(Geocoder::Query.new('Hall'), binding) do
      reads += 1
      hall
    end
    receipt = Geocoder::Catalog.confirm('Hall', results, binding: binding, selected: 'hall-south')

    assert_equal 2, receipt.candidates.size
    assert_equal %w[hall-north hall-south], receipt.candidates.map(&:id)
    assert_equal [20, 20], receipt.selected.coordinates
    assert_equal 'South', receipt.selected.provenance[:segment]
    assert_equal 'regions', receipt.selected.provenance[:directory]
    assert_equal 'v1', receipt.selected.provenance[:version]

    Geocoder::Catalog.execute(Geocoder::Query.new('Hall'), binding) { reads += 1; hall }
    assert_equal 1, reads
  end

  def test_same_directory_different_conditions_are_not_collapsed
    central = Geocoder::Catalog::Binding.new(directory: 'regions', version: 'v1', conditions: { region: 'Central' })
    south = Geocoder::Catalog::Binding.new(directory: 'regions', version: 'v1', conditions: { region: 'South' })
    reads = 0
    Geocoder::Catalog.execute(Geocoder::Query.new('Plaza'), central) do
      reads += 1
      [{'id' => 'p-c', 'coordinates' => [3, 4]}]
    end
    Geocoder::Catalog.execute(Geocoder::Query.new('Plaza'), south) do
      reads += 1
      [{'id' => 'p-s', 'coordinates' => [7, 8]}]
    end
    Geocoder::Catalog.execute(Geocoder::Query.new('Plaza'), central) { reads += 1 }
    Geocoder::Catalog.execute(Geocoder::Query.new('Plaza'), south) { reads += 1 }
    assert_equal 2, reads
    assert_not_equal central.key_token, south.key_token
  end

  def test_same_directory_different_normalization_contexts_are_separate
    business = Geocoder::Catalog::Binding.new(directory: 'dirs', version: 'v1', normalizer: 'business')
    canonical = Geocoder::Catalog::Binding.new(directory: 'dirs', version: 'v1', normalizer: 'canonical')
    reads = 0
    Geocoder::Catalog.execute(Geocoder::Query.new('Plaza'), business) { reads += 1; [{'coordinates' => [3, 4]}] }
    Geocoder::Catalog.execute(Geocoder::Query.new('Plaza'), canonical) { reads += 1; [{'coordinates' => [9, 9]}] }
    assert_equal 2, reads
    assert_not_equal business.key_token, canonical.key_token
  end

  def test_same_directory_two_supply_sources_are_separate
    from_test = Geocoder::Catalog::Binding.new(directory: 'dirs', version: 'v1', source: 'test')
    from_http = Geocoder::Catalog::Binding.new(directory: 'dirs', version: 'v1', source: 'nominatim')
    reads = 0
    Geocoder::Catalog.execute(Geocoder::Query.new('Plaza'), from_test) { reads += 1; [{'coordinates' => [3, 4]}] }
    Geocoder::Catalog.execute(Geocoder::Query.new('Plaza'), from_http) { reads += 1; [{'coordinates' => [5, 6]}] }
    Geocoder::Catalog.execute(Geocoder::Query.new('Plaza'), from_test) { reads += 1 }
    Geocoder::Catalog.execute(Geocoder::Query.new('Plaza'), from_http) { reads += 1 }
    assert_equal 2, reads
    assert_not_equal from_test.result_key('Plaza'), from_http.result_key('Plaza')
  end

  def test_publish_failure_keeps_previous_configuration
    Geocoder::Catalog.publish('regions', 'v1', normalizer: 'title',
      entries: [{ id: 'p1', coordinates: [3, 4] }])

    assert_raises Geocoder::Catalog::UpdateError do
      Geocoder::Catalog.publish('regions', 'v2-bad', entries: [{ no_id: true }])
    end
    assert_equal 'title', Geocoder::Catalog.version('regions', 'v1').normalizer
    assert_nil Geocoder::Catalog.version('regions', 'v2-bad')
  end

  def test_failed_lookup_is_not_cached_as_a_candidate
    binding = Geocoder::Catalog::Binding.new(directory: 'regions', version: 'v1')
    reads = 0
    assert_raises RuntimeError do
      Geocoder::Catalog.execute(Geocoder::Query.new('Broken'), binding) { reads += 1; raise 'boom' }
    end
    Geocoder::Catalog.execute(Geocoder::Query.new('Broken'), binding) { reads += 1; [{'coordinates' => [1, 1]}] }
    assert_equal 2, reads
  end

  def test_scoped_empty_result_is_not_cached_as_full_list
    scoped = Geocoder::Catalog::Binding.new(
      directory: 'regions', version: 'v1', scope: 'region', conditions: { region: 'North' })
    full = Geocoder::Catalog::Binding.new(directory: 'regions', version: 'v1', scope: 'all')
    candidates = [{ 'id' => 'a', 'coordinates' => [1, 1] }, { 'id' => 'b', 'coordinates' => [2, 2] }]
    reads = 0
    assert_equal [], Geocoder::Catalog.execute(Geocoder::Query.new('Plaza'), scoped) { reads += 1; [] }
    full_result = Geocoder::Catalog.execute(Geocoder::Query.new('Plaza'), full) { reads += 1; candidates }
    assert_equal 2, full_result.size
    Geocoder::Catalog.execute(Geocoder::Query.new('Plaza'), scoped) { reads += 1 }
    Geocoder::Catalog.execute(Geocoder::Query.new('Plaza'), full) { reads += 1 }
    assert_equal 2, reads

    entries = Geocoder::Catalog.store.send(:instance_variable_get, :@entries).values
    scoped_entry = entries.find { |entry| entry.binding == scoped }
    full_entry = entries.find { |entry| entry.binding == full }
    assert_equal false, scoped_entry.complete
    assert_equal true, full_entry.complete
    assert_not_equal scoped_entry.key, full_entry.key
  end

  def test_revoke_only_clears_results_for_matching_directory_scope
    v1 = Geocoder::Catalog::Binding.new(directory: 'regions', version: 'v1')
    v2 = Geocoder::Catalog::Binding.new(directory: 'regions', version: 'v2')
    other = Geocoder::Catalog::Binding.new(directory: 'other', version: 'v1')
    Geocoder::Catalog.execute(Geocoder::Query.new('X'), v1) { [{'coordinates' => [1, 1]}] }
    Geocoder::Catalog.execute(Geocoder::Query.new('X'), v2) { [{'coordinates' => [2, 2]}] }
    Geocoder::Catalog.execute(Geocoder::Query.new('X'), other) { [{'coordinates' => [3, 3]}] }

    removed = Geocoder::Catalog.revoke(directory: 'regions', version: 'v1')
    assert_equal 1, removed.size

    tokens = Geocoder::Catalog.store.keys.map do |key|
      Geocoder::Catalog.parse_key_token(key.split(Geocoder::Catalog::KEY_SEPARATOR, 2).last)
    end
    assert_false tokens.any? { |token| token['d'] == 'regions' && token['v'] == 'v1' }
    assert tokens.any? { |token| token['d'] == 'regions' && token['v'] == 'v2' }
    assert tokens.any? { |token| token['d'] == 'other' }
  end

  def test_segment_revocation_rereads_only_affected_branch
    Geocoder::Catalog.publish('dirs', 'v1', segments: { 'Central' => { revoked: false }, 'South' => { revoked: false } }, entries: [])
    central = Geocoder::Catalog::Binding.new(directory: 'dirs', version: 'v1', segment: 'Central')
    south = Geocoder::Catalog::Binding.new(directory: 'dirs', version: 'v1', segment: 'South')
    reads = 0
    Geocoder::Catalog.execute(Geocoder::Query.new('Plaza'), central) { reads += 1; [{'coordinates' => [1, 1]}] }
    Geocoder::Catalog.execute(Geocoder::Query.new('Plaza'), south) { reads += 1; [{'coordinates' => [2, 2]}] }

    Geocoder::Catalog.revoke_segment('dirs', 'v1', 'Central')

    Geocoder::Catalog.execute(Geocoder::Query.new('Plaza'), central) { reads += 1; [{'coordinates' => [1, 1]}] }
    Geocoder::Catalog.execute(Geocoder::Query.new('Plaza'), south) { reads += 1; [{'coordinates' => [2, 2]}] }
    assert_equal 3, reads
    assert_equal true, Geocoder::Catalog.version('dirs', 'v1').segment_revoked?('Central')
    assert_false Geocoder::Catalog.version('dirs', 'v1').segment_revoked?('South')
  end

  def test_confirmation_receipt_pins_old_candidates_and_explains_drift
    Geocoder::Catalog.publish('regions', 'v1', normalizer: 'title',
      segments: { 'Central' => { revoked: false }, 'South' => { revoked: false } },
      entries: [
        { id: 'p1', name: 'Plaza', coordinates: [3, 4], segment: 'Central' },
        { id: 'p2', name: 'Plaza', coordinates: [1, 1], segment: 'South' }
      ])
    old_binding = Geocoder::Catalog::Binding.new(
      directory: 'regions', version: 'v1', normalizer: 'title', segment: 'Central')
    old_candidates = [
      { 'id' => 'p1', 'name' => 'Plaza', 'coordinates' => [3, 4], 'segment' => 'Central' },
      { 'id' => 'p2', 'name' => 'Plaza', 'coordinates' => [1, 1], 'segment' => 'South' }
    ]
    receipt = Geocoder::Catalog.confirm('Plaza', old_candidates, binding: old_binding,
      selected: 'p1', constraints: { region: 'Central' })

    Geocoder::Catalog.publish('regions', 'v2', normalizer: 'business',
      segments: { 'Central' => { revoked: true }, 'South' => { revoked: false } },
      entries: [
        { id: 'p2', name: 'Plaza', coordinates: [5, 6], segment: 'South' },
        { id: 'p3', name: 'Plaza', coordinates: [9, 9], segment: 'South' }
      ])

    assert_equal [3, 4], receipt.selected.coordinates
    assert_equal({ 'region' => 'Central' }, receipt.constraints)
    assert_equal 2, receipt.candidates.size

    explanation = receipt.explain(Geocoder::Catalog.version('regions', 'v2'))
    p1 = explanation.find { |item| item[:candidate_id] == 'p1' }
    p2 = explanation.find { |item| item[:candidate_id] == 'p2' }

    assert_equal :unavailable, p1[:status]
    codes = p1[:reasons].map { |reason| reason[:code] }
    assert codes.include?(:segment_revoked)
    assert codes.include?(:removed_from_catalog)
    assert codes.include?(:normalization_changed)

    assert_equal :relocated, p2[:status]
    assert p2[:reasons].map { |reason| reason[:code] }.include?(:relocated)
    assert_same receipt, Geocoder::Catalog.receipt(receipt.id)
  end

  def test_http_cache_key_and_reads_are_version_bound
    Geocoder.configure(cache: {})
    lookup = Geocoder::Lookup::CatalogCountingHttp.new
    v1 = Geocoder::Query.new('Plaza', catalog: { directory: 'regions', version: 'v1' })
    v2 = Geocoder::Query.new('Plaza', catalog: { directory: 'regions', version: 'v2' })

    lookup.queue_body('[{"latitude":3,"longitude":4}]')
    lookup.queue_body('[{"latitude":5,"longitude":6}]')

    lookup.send(:fetch_raw_data, v1)
    lookup.send(:fetch_raw_data, v1)
    lookup.send(:fetch_raw_data, v2)

    assert_equal 2, lookup.requests
    assert lookup.send(:cache_key, v1).include?('v=v1')
    assert lookup.send(:cache_key, v2).include?('v=v2')
  end

  private

  def stub_plaza(coordinates)
    Geocoder::Lookup::Test.add_stub('Plaza', [{'coordinates' => coordinates}])
  end

  def plaza_via_block(version)
    Geocoder.catalog(directory: 'regions', version: version) do
      Geocoder.coordinates('Plaza')
    end
  end
end

module Geocoder
  module Lookup
    class CatalogHttpResponseDouble
      attr_reader :code, :body

      def initialize(code, body)
        @code = code.to_s
        @body = body
      end

      def [](_key)
        nil
      end
    end

    class CatalogCountingHttp < Base
      attr_reader :requests

      def initialize
        super
        @requests = 0
        @bodies = []
      end

      def name
        'Catalog Counting HTTP'
      end

      def queue_body(body)
        @bodies << body
      end

      private

      def base_query_url(_query)
        'http://catalog.example.local/lookup?'
      end

      def make_api_request(_query)
        @requests += 1
        CatalogHttpResponseDouble.new('200', @bodies.shift || '[{"latitude":1,"longitude":2}]')
      end
    end
  end
end
