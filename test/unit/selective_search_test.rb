# encoding: utf-8
require 'test_helper'

class SelectiveSearchTest < GeocoderTestCase

  def setup
    @_original_lookup = Geocoder.config.lookup
    Geocoder.configure(:lookup => :test)
    Geocoder::Lookup::Test.add_stub("Hall", [hall_north, hall_south])
  end

  def teardown
    Geocoder::Lookup::Test.reset
    Geocoder::SelectiveSearch.reset_registry!
    Geocoder.configure(:lookup => @_original_lookup)
  end

  def test_selects_unique_match_in_confirmed_district
    search = Geocoder.selective_search("Hall", :application_id => "APP-1")

    decision = search.select(:district => "South")

    assert decision.selected?
    assert_equal [40.0, -74.0], decision.coordinates
    assert_equal 1, decision.position
    assert_equal "hall-south", decision.candidate.source_id
  end

  def test_missing_match_stays_pending
    search = Geocoder.selective_search("Hall", :application_id => "APP-1")

    decision = search.select(:district => "West")

    assert decision.pending?
    assert_nil decision.candidate
    assert_nil decision.coordinates
    assert_nil decision.position
  end

  def test_first_candidate_is_not_treated_as_found
    search = Geocoder.selective_search("Hall", :application_id => "APP-1")

    decision = search.select(:district => "South")

    assert decision.selected?
    refute_equal [41.0, -75.0], decision.coordinates
    refute_equal "hall-north", decision.candidate.source_id
  end

  def test_ambiguity_is_kept_when_several_candidates_match
    Geocoder::Lookup::Test.add_stub("Hall", [
      hall_north, hall_south, hall_south_annex
    ])
    search = Geocoder.selective_search("Hall", :application_id => "APP-1")

    decision = search.select(:district => "South")

    assert decision.ambiguous?
    assert_nil decision.candidate
    assert_nil decision.coordinates
    assert_equal 2, decision.matched.size
  end

  def test_refresh_recognizes_identity_of_previous_confirmation
    search = Geocoder.selective_search("Hall", :application_id => "APP-1")
    search.confirm(1, :basis => {:district => "South"})

    # directory updates ordering and splits the address into two entries
    Geocoder::Lookup::Test.add_stub("Hall", [
      hall_south.merge('source_id' => 'hall-south-annex'),
      hall_north,
      hall_south
    ])
    search.refresh

    decision = search.select(:district => "South")

    assert decision.selected?
    assert decision.from_confirmation?
    assert_equal "hall-south", decision.candidate.source_id
    assert_equal 2, decision.position
    assert_equal [40.0, -74.0], decision.coordinates
  end

  def test_confirmation_retired_when_source_disappears
    search = Geocoder.selective_search("Hall", :application_id => "APP-1")
    confirmation = search.confirm(1, :basis => {:district => "South"})

    Geocoder::Lookup::Test.add_stub("Hall", [
      hall_north, hall_south.merge('source_id' => 'hall-south-reissued')
    ])
    search.refresh

    decision = search.select(:district => "South")

    assert confirmation.historical?
    refute decision.from_confirmation?
  end

  def test_plain_search_keeps_original_order_and_first_result
    results = Geocoder.search("Hall")

    assert_equal 2, results.size
    assert_equal "hall-north", results.first.source_id
    assert_equal [41.0, -75.0], Geocoder.coordinates("Hall")
  end

  def test_new_search_for_same_application_does_not_overwrite_approval
    first = Geocoder.selective_search("Hall", :application_id => "APP-1")
    confirmation = first.confirm(1, :basis => {:district => "South"})

    second = Geocoder.selective_search("Hall", :application_id => "APP-1")
    second.refresh

    assert_same confirmation, second.confirmation
    assert_equal "hall-south", second.confirmation.source_id
    assert_equal [40.0, -74.0], second.confirmation.coordinates
  end

  def test_confirmations_are_scoped_per_application
    first = Geocoder.selective_search("Hall", :application_id => "APP-1")
    first.confirm(1, :basis => {:district => "South"})

    other = Geocoder.selective_search("Hall", :application_id => "APP-2")

    assert_nil other.confirmation
  end

  def test_scope_change_retires_confirmation_to_history
    search = Geocoder.selective_search("Hall", :application_id => "APP-1")
    confirmation = search.confirm(1, :basis => {:district => "South"})
    search.refresh

    decision = search.select(:district => "East")

    assert confirmation.historical?
    assert decision.pending?
    assert_nil decision.coordinates
    refute_equal confirmation.coordinates, decision.coordinates
  end

  def test_confirmation_records_source_and_basis
    search = Geocoder.selective_search("Hall", :application_id => "APP-1")

    confirmation = search.confirm(1, :basis => {:district => "South"})

    assert_equal "APP-1", confirmation.application_id
    assert_equal "Hall", confirmation.query_text
    assert_equal "hall-south", confirmation.source_id
    assert_equal "Hall", confirmation.display_name
    assert_equal [40.0, -74.0], confirmation.coordinates
    assert_equal "South", confirmation.attributes['district']
    assert_equal({"district" => "South"}, confirmation.basis)
    refute confirmation.historical?
  end

  def test_providers_are_not_merged_on_display_name_alone
    Geocoder::Lookup::Test.add_stub("Hall", [
      hall_directory_a, hall_directory_b
    ])
    search = Geocoder.selective_search("Hall", :application_id => "APP-1")

    decision = search.select(:district_code => "S01")

    assert_equal 2, search.candidates.size
    assert decision.ambiguous?
    assert_equal 1, decision.matched.size
    assert_equal 1, decision.indeterminate.size
    assert_nil decision.coordinates
  end

  def test_preview_keeps_entries_and_matching_basis_without_confirming
    search = Geocoder.selective_search("Hall", :application_id => "APP-1")

    decision = search.preview(:district => "South")

    assert_equal 2, decision.entries.size
    assert_equal({:district => :unmatched}, decision.entries[0].basis)
    assert_equal({:district => :matched}, decision.entries[1].basis)
    assert_nil search.confirmation
  end

  def test_confirming_deprecated_source_requires_reselection
    search = Geocoder.selective_search("Hall", :application_id => "APP-1")
    receipt = search.confirm(1, :basis => {:district => "South"})

    Geocoder::Lookup::Test.add_stub("Hall", [
      hall_north.merge('deprecated' => true), hall_south
    ])
    search.refresh

    error = assert_raise Geocoder::DeprecatedSourceError do
      search.confirm(0, :basis => {:district => "North"})
    end
    assert_match(/deprecated/, error.message)
    assert_match(/hall-north/, error.message)

    # existing delivery receipt is unchanged
    assert_same receipt, search.confirmation
    assert_equal "hall-south", search.confirmation.source_id
    assert_equal [40.0, -74.0], search.confirmation.coordinates
  end

  private

  def hall_north
    {
      'coordinates'   => [41.0, -75.0],
      'latitude'      => 41.0,
      'longitude'     => -75.0,
      'display_name'  => 'Hall',
      'address'       => '1 North Way',
      'district'      => 'North',
      'source_id'     => 'hall-north'
    }
  end

  def hall_south
    {
      'coordinates'   => [40.0, -74.0],
      'latitude'      => 40.0,
      'longitude'     => -74.0,
      'display_name'  => 'Hall',
      'address'       => '1 South Way',
      'district'      => 'South',
      'source_id'     => 'hall-south'
    }
  end

  def hall_south_annex
    hall_south.merge(
      'address'   => '2 South Way',
      'source_id' => 'hall-south-annex'
    )
  end

  def hall_directory_a
    {
      'coordinates'   => [40.5, -74.5],
      'latitude'      => 40.5,
      'longitude'     => -74.5,
      'display_name'  => 'Hall',
      'district_code' => 'S01',
      'provider'      => 'directory_a',
      'source_id'     => 'directory-a-hall'
    }
  end

  def hall_directory_b
    {
      'coordinates'   => [40.6, -74.6],
      'latitude'      => 40.6,
      'longitude'     => -74.6,
      'display_name'  => 'Hall',
      'provider'      => 'directory_b',
      'source_id'     => 'directory-b-hall'
    }
  end
end
