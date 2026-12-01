# encoding: utf-8
require "test_helper"

class SmartLocationPlace < Place
  geocoded_by :address,
    :location_policy => :address_identity,
    :location_directory => lambda { |address| SmartLocationPlace.directory.call(address) }

  class << self
    attr_accessor :directory
  end
end

class LegacyLocationPlace < Place
  geocoded_by :address
end

class ConfirmOnlyLocationPlace < Place
  geocoded_by :address
end

class PersistedSmartLocationPlace < SmartLocationPlace
  def self.column_names
    %w[geocoder_state]
  end
end

class ModelLocationTest < GeocoderTestCase
  def setup
    super
    @calls = []
    SmartLocationPlace.directory = lambda do |address|
      @calls << address
      case address
      when "Site B" then [9, 9]
      when "Site C" then [5, 6]
      end
    end
  end

  def test_geocode_keeps_manual_location_for_formatting_only_change
    place = SmartLocationPlace.new("Desk", "Site A")
    place.confirm_location([3, 4])

    place.address = "Site A   "
    result = place.geocode

    assert_equal [3, 4], result
    assert_equal [3, 4], place.to_coordinates
    assert_equal :manual, place.location_source
    assert_equal [], @calls
    assert_equal :unchanged, place.geocode_receipt.status
  end

  def test_geocode_adopts_new_location_after_business_change
    place = SmartLocationPlace.new("Desk", "Site A")
    place.confirm_location([3, 4])
    place.address = "Site B"

    place.geocode

    assert_equal [9, 9], place.to_coordinates
    assert_equal :automatic, place.location_source
    assert_equal ["Site B"], @calls
    assert_equal :adopted, place.geocode_receipt.status
  end

  def test_preview_is_read_only_and_accept_explicitly_adopts
    place = SmartLocationPlace.new("Desk", "Site A")
    place.confirm_location([3, 4])
    place.address = "Site C"

    suggestion = place.geocode_preview

    assert_equal [5, 6], suggestion.coordinates
    assert_equal [3, 4], place.to_coordinates
    assert_equal :manual, place.location_source
    assert_equal :suggested, place.geocode_preview_receipt.status

    receipt = place.accept_location_suggestion(suggestion)
    assert_equal [5, 6], place.to_coordinates
    assert_equal :automatic, place.location_source
    assert_equal :adopted, receipt.status
  end

  def test_unrelated_field_does_not_trigger_lookup
    place = SmartLocationPlace.new("Desk", "Site A")
    place.confirm_location([3, 4])

    place.name = "Desk 2"
    place.geocode

    assert_equal [3, 4], place.to_coordinates
    assert_equal :manual, place.location_source
    assert_equal [], @calls
  end

  def test_legacy_geocode_still_queries_on_every_call
    Geocoder.configure(:lookup => :test)
    Geocoder::Lookup::Test.add_stub("Site A", [{ "coordinates" => [1, 2] }])
    place = LegacyLocationPlace.new("Desk", "Site A")

    place.geocode
    assert_equal [1, 2], place.to_coordinates

    Geocoder::Lookup::Test.add_stub("Site A", [{ "coordinates" => [7, 8] }])
    place.geocode
    assert_equal [7, 8], place.to_coordinates
  ensure
    Geocoder::Lookup::Test.reset
  end

  def test_explicit_confirmation_alone_opts_into_location_protection
    place = ConfirmOnlyLocationPlace.new("Desk", "Site A")
    place.confirm_location([3, 4])
    place.address = "Site A "

    place.geocode

    assert_equal [3, 4], place.to_coordinates
    assert_equal :manual, place.location_source
    assert_equal :unchanged, place.geocode_receipt.status
  end

  def test_started_lookup_cannot_replace_later_manual_decision
    place = SmartLocationPlace.new("Desk", "Site A")
    place.confirm_location([3, 4])
    place.address = "Site B"
    request = place.start_geocode_suggestion

    place.address = "Site C"
    place.confirm_location([5, 6])
    receipt = place.finish_geocode_suggestion(request)

    assert_equal [5, 6], place.to_coordinates
    assert_equal :manual, place.location_source
    assert_equal :stale, receipt.status
    assert_equal ["Site B"], @calls
  end

  def test_confirmed_state_can_be_read_back_from_configured_column
    place = PersistedSmartLocationPlace.new("Desk", "Site A")
    place.confirm_location([3, 4])
    place.instance_variable_set(:@geocoder_location_state, nil)

    assert_equal [3, 4], place.location_state.coordinates
    assert_equal :manual, place.location_source
    assert place.location_confirmed?
  end

  def test_newer_persisted_confirmation_wins_over_an_old_instance
    original = PersistedSmartLocationPlace.new("Desk", "Site A")
    original.confirm_location([3, 4])

    stale = PersistedSmartLocationPlace.new("Desk", "Site A")
    stale.geocoder_state = original.geocoder_state
    stale.address = "Site B"
    request = stale.start_geocode_suggestion

    latest = PersistedSmartLocationPlace.new("Desk", "Site A")
    latest.geocoder_state = stale.geocoder_state
    latest.address = "Site C"
    latest.confirm_location([5, 6])

    stale.geocoder_state = latest.geocoder_state
    receipt = stale.finish_geocode_suggestion(request)

    assert_equal :stale, receipt.status
    assert_equal [5, 6], stale.location_state.coordinates
    assert_equal :manual, stale.location_source
  end
end
