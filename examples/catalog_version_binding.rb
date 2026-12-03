#!/usr/bin/env ruby
# Demonstrates version-bound caching for business location catalogs.
#
# A place name such as "Plaza" can survive a regional directory swap while
# pointing at new physical coordinates. Declaring the catalog directory and
# version makes cache entries shareable only for the same business input,
# supply path, normalization context and catalog revision. Calls that do
# not declare a catalog version keep using Geocoder's original cache key.
#
# Run with: ruby examples/catalog_version_binding.rb

$LOAD_PATH.unshift(File.expand_path('../lib', __dir__))

require 'json'
require 'geocoder'
require 'geocoder/lookups/test'

Geocoder.configure(lookup: :test, ip_lookup: :test, units: :km, cache: {})

reads = 0
Geocoder::Lookup::Test.singleton_class.alias_method(:read_stub_without_count, :read_stub)
Geocoder::Lookup::Test.define_singleton_method(:read_stub) do |text|
  reads += 1
  read_stub_without_count(text)
end

def stub_plaza(coordinates)
  Geocoder::Lookup::Test.add_stub('Plaza', [{'coordinates' => coordinates}])
end

def plaza(version)
  Geocoder.catalog(directory: 'regions', version: version) do
    Geocoder.coordinates('Plaza')
  end
end

# V1: Plaza is [3, 4]; two V1 calls share one read. V2: Plaza is [5, 6] and
# is a new read. The final V1 call still returns [3, 4] from the V1 binding.
Geocoder::Catalog.reset!
reads = 0
sequence = []
stub_plaza([3, 4]); sequence << plaza('v1')
stub_plaza([3, 4]); sequence << plaza('v1')
stub_plaza([5, 6]); sequence << plaza('v2')
stub_plaza([3, 4]); sequence << plaza('v1')

observed = [sequence, reads]
expected = [[[3, 4], [3, 4], [5, 6], [3, 4]], 2]
puts "critical sequence: #{JSON.generate(observed)}"
raise 'catalog version binding failed' unless observed == expected

# Multiple candidates stay individually identifiable and revocable per scope.
Geocoder::Catalog.reset!
Geocoder::Catalog.publish('regions', 'v1',
  segments: { 'Central' => { revoked: false }, 'South' => { revoked: false } },
  entries: [
    { id: 'plaza-central', name: 'Plaza', coordinates: [3, 4], segment: 'Central' },
    { id: 'plaza-south', name: 'Plaza', coordinates: [20, 20], segment: 'South' }
  ])

binding = Geocoder::Catalog::Binding.new(directory: 'regions', version: 'v1')
candidates = [
  { 'id' => 'plaza-central', 'coordinates' => [3, 4], 'segment' => 'Central' },
  { 'id' => 'plaza-south', 'coordinates' => [20, 20], 'segment' => 'South' }
]
results = Geocoder::Catalog.execute(Geocoder::Query.new('Plaza'), binding) { candidates }
receipt = Geocoder::Catalog.confirm('Plaza', results, binding: binding, selected: 'plaza-central')
puts "confirmed candidates: #{receipt.candidates.map(&:id).inspect}, selected=#{receipt.selected.id}"

Geocoder::Catalog.publish('regions', 'v2', normalizer: 'business',
  segments: { 'Central' => { revoked: true }, 'South' => { revoked: false } },
  entries: [{ id: 'plaza-south', coordinates: [5, 6], segment: 'South' }])

explanation = receipt.explain(Geocoder::Catalog.version('regions', 'v2'))
explanation.each do |item|
  puts "explain #{item[:candidate_id]}: status=#{item[:status]} reasons=#{item[:reasons].map { |r| r[:code] }.join(',')}"
end

removed = Geocoder::Catalog.revoke(directory: 'regions', version: 'v1')
puts "revoked v1 catalog entries: #{removed.size} (v2 and other directories untouched)"
puts 'CATALOG_VERSION_BINDING_EXAMPLE_OK'
