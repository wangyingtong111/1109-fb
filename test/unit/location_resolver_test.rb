# encoding: utf-8
require "test_helper"

class LocationResolverTest < GeocoderTestCase
  def setup
    super
    @calls = []
    @directory = lambda do |address|
      @calls << address
      case Geocoder::AddressIdentity.normalize(address)
      when "site a" then [3, 4]
      when "site b" then [9, 9]
      when "site c" then [5, 6]
      end
    end
    @resolver = Geocoder::LocationResolver.new(directory: @directory)
  end

  def manual_a
    state, = @resolver.confirm(nil, address: "Site A", coordinates: [3, 4])
    state
  end

  def test_address_identity_ignores_presentation_only_changes
    assert_equal "site a", Geocoder::AddressIdentity.normalize("  Site A  ")
    assert_equal "site a", Geocoder::AddressIdentity.normalize("site-a")
    assert_equal "site a", Geocoder::AddressIdentity.normalize("Site\nA")
    assert_equal "site a", Geocoder::AddressIdentity.normalize("Site A.")
    assert Geocoder::AddressIdentity.same?("Site A", "site-a")
  end

  def test_manual_location_is_reused_for_same_identity
    state = manual_a
    state, receipt = @resolver.resolve(state, address: "Site A ")

    assert_equal [3, 4], state.coordinates
    assert_equal :manual, state.source
    assert_equal :unchanged, receipt.status
    assert_equal [], @calls
    assert_equal 0, @resolver.lookup_count
  end

  def test_new_identity_adopts_real_lookup_result
    state = manual_a
    state, receipt = @resolver.resolve(state, address: "Site B")

    assert_equal [9, 9], state.coordinates
    assert_equal :automatic, state.source
    assert_equal :adopted, receipt.status
    assert_equal ["Site B"], @calls
    assert_equal 1, @resolver.lookup_count
  end

  def test_empty_lookup_keeps_previous_manual_location
    state = manual_a
    state, receipt = @resolver.resolve(state, address: "Unknown")

    assert_equal [3, 4], state.coordinates
    assert_equal :manual, state.source
    assert_equal :empty, receipt.status
    assert receipt.empty?
    assert_equal ["Unknown"], @calls
  end

  def test_preview_does_not_change_confirmed_state_until_accept
    state = manual_a
    before = state.to_h
    suggestion = @resolver.preview(state, address: "Site B")

    assert_equal [9, 9], suggestion.coordinates
    assert suggestion.available?
    assert_equal before, state.to_h
    assert_equal :manual, state.source
    assert_equal [3, 4], state.coordinates
    assert_equal ["Site B"], @calls

    state, receipt = @resolver.accept(state, suggestion: suggestion,
                                      address: "Site B")
    refute_equal before, state.to_h
    assert_equal [9, 9], state.coordinates
    assert_equal :automatic, state.source
    assert_equal :adopted, receipt.status
  end

  def test_late_result_is_archived_without_replacing_new_manual_decision
    state = manual_a
    request = @resolver.start(state, address: "Site B")

    state, manual_receipt = @resolver.confirm(
      state,
      address: "Site C",
      coordinates: [5, 6]
    )
    assert_equal [5, 6], state.coordinates
    assert_equal :manual, state.source
    assert_equal :manual_confirmed, manual_receipt.status

    state, receipt = @resolver.finish(state, request, address: "Site C")

    assert_equal [5, 6], state.coordinates
    assert_equal :manual, state.source
    assert_equal :stale, receipt.status
    assert receipt.stale?
    assert_equal :stale, receipt.suggestion.status
    assert_equal ["Site B"], @calls
  end

  def test_returning_to_an_old_looking_address_uses_current_identity
    state = manual_a
    state, = @resolver.resolve(state, address: "Site C")
    assert_equal [5, 6], state.coordinates
    assert_equal :automatic, state.source

    state, receipt = @resolver.resolve(state, address: "site-a.")

    assert_equal :adopted, receipt.status
    assert_equal [3, 4], state.coordinates
    assert_equal "site-a.", state.address
    assert_equal "site a", state.identity
    assert_equal ["Site C", "site-a."], @calls
  end

  def test_empty_cancel_and_accept_receipts_are_inspectable
    state = manual_a
    state, empty_receipt = @resolver.resolve(state, address: "Unknown")
    assert empty_receipt.empty?
    assert_equal 1, state.receipts_for(:empty).size

    pending = @resolver.start(state, address: "Site B")
    suggestion = pending.suggestion
    state, cancelled_receipt = @resolver.cancel(state, suggestion: suggestion,
                                                address: "Site B")
    assert cancelled_receipt.cancelled?
    assert_equal 1, state.receipts_for(:cancelled).size

    state, accepted_receipt = @resolver.resolve(state, address: "Site B")
    assert accepted_receipt.adopted?
    assert_equal 1, state.receipts_for(:adopted).size
  end

  def test_state_round_trip_preserves_sources_and_receipt_statuses
    state = manual_a
    state, = @resolver.resolve(state, address: "Unknown")
    state, = @resolver.cancel(state, address: "Unknown")

    restored = Geocoder::LocationState.from_json(state.to_h.to_json)

    assert_equal :manual, restored.source
    assert_equal [3, 4], restored.coordinates
    assert restored.receipt.cancelled?
    assert_equal 1, restored.receipts_for(:empty).size
    assert_equal 1, restored.receipts_for(:cancelled).size
  end

  def test_newer_empty_lookup_invalidates_an_older_preview
    response = [9, 9]
    resolver = Geocoder::LocationResolver.new(directory: ->(_address) { response })
    state, = resolver.confirm(nil, address: "Site A", coordinates: [3, 4])
    old_preview = resolver.preview(state, address: "Site B")
    assert old_preview.available?

    response = nil
    state, empty_receipt = resolver.resolve(state, address: "Site B")
    assert empty_receipt.empty?

    state, receipt = resolver.accept(state, suggestion: old_preview,
                                     address: "Site B")
    assert receipt.stale?
    assert_equal [3, 4], state.coordinates
    assert_equal :manual, state.source
  end

  def test_plain_hash_can_be_used_as_a_synthetic_directory
    resolver = Geocoder::LocationResolver.new("Site B" => [9, 9])
    state, = resolver.confirm(nil, address: "Site A", coordinates: [3, 4])
    state, receipt = resolver.resolve(state, address: "Site B")

    assert_equal :adopted, receipt.status
    assert_equal [9, 9], state.coordinates
    assert_equal 1, resolver.lookup_count
  end

  def test_lookup_failure_is_a_receipt_and_keeps_confirmation
    resolver = Geocoder::LocationResolver.new(
      directory: ->(_address) { raise "directory unavailable" }
    )
    state, = resolver.confirm(nil, address: "Site A", coordinates: [3, 4])
    state, receipt = resolver.resolve(state, address: "Site B")

    assert receipt.error?
    assert_match(/directory unavailable/, receipt.message)
    assert_equal [3, 4], state.coordinates
    assert_equal :manual, state.source
  end
end
