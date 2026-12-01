# encoding: utf-8
require 'test_helper'

class AntimeridianTest < GeocoderTestCase

  def setup
    super
    Geocoder.configure(:units => :km)
  end

  def test_bounding_box_uses_two_continuous_longitude_ranges
    box = Geocoder::Calculations.bounding_box([0, 179.9], 40, :units => :km)
    assert box[1] > box[3]
    assert_equal [[box[1], 180.0], [-180.0, box[3]]],
      Geocoder::Calculations.longitude_ranges(box)
  end

  def test_candidates_on_both_sides_of_180_are_in_bounding_box
    box = Geocoder::Calculations.bounding_box([0, 179.9], 40, :units => :km)
    assert Geocoder::Calculations.within_bounding_box?([0, 179.8], box)
    assert Geocoder::Calculations.within_bounding_box?([0, -179.9], box)
  end

  def test_distance_uses_short_path_across_180
    distance = Geocoder::Calculations.distance_between(
      [0, 179.9], [0, -179.9], :units => :km)
    assert_in_delta 22.24, distance, 0.05
  end

  def test_nearest_orders_by_actual_distance_and_rejects_corner
    points = [
      { :id => 'A', :coordinates => [0, -179.9] },
      { :id => 'B', :coordinates => [0, 179.8] },
      { :id => 'corner', :coordinates => [0.35, 0.35] }
    ]
    matches = Geocoder::Calculations.nearest_with_metadata(
      points, [0, 179.9], 40, :units => :km)

    assert_equal %w[B A], matches.map(&:id)
    assert matches.all?(&:candidate)
    assert !matches.map(&:id).include?('corner')
  end

  def test_corner_can_be_a_candidate_but_fail_exact_radius
    result = Geocoder::Calculations.distance_and_candidate(
      [0, 0], [0.35, 0.35], 40, :units => :km)
    assert result[:candidate]
    assert_operator result[:distance], :>, 40
  end

  def test_180_and_minus_180_merge_only_for_same_business_identity
    duplicate = [
      { :id => 'same', :coordinates => [0, 180] },
      { :id => 'same', :coordinates => [0, -180] }
    ]
    different = [
      { :id => 'one', :coordinates => [0, 180] },
      { :id => 'two', :coordinates => [0, -180] }
    ]

    assert_equal ['same'], Geocoder::Calculations.nearest(
      duplicate, [0, 179.9], 40, :units => :km).map { |r| r[:id] }
    assert_equal %w[one two], Geocoder::Calculations.nearest(
      different, [0, 179.9], 40, :units => :km).map { |r| r[:id] }
  end

  def test_equal_distances_use_stable_business_number_tie_breaker
    points = [
      { :id => 'B', :coordinates => [0, 0.1] },
      { :id => 'A', :coordinates => [0, -0.1] }
    ]
    matches = Geocoder::Calculations.nearest(
      points, [0, 0], 40, :units => :km, :tie_breaker => :id)
    assert_equal %w[A B], matches.map { |r| r[:id] }
  end

  def test_next_page_keeps_cursor_center_radius_and_units
    points = [
      { :id => 'A', :coordinates => [0, -179.9] },
      { :id => 'B', :coordinates => [0, 179.8] }
    ]
    first = Geocoder::Calculations.nearest_page(
      points, [0, 179.9], 40, :units => :km, :per_page => 1)
    second = Geocoder::Calculations.nearest_page(
      points, [0, 0], 1, :units => :mi, :cursor => first.next_cursor)

    assert_equal ['B'], first.items.map(&:id)
    assert_equal ['A'], second.items.map(&:id)
    assert_equal 2, second.total
  end

  def test_sql_bounding_box_condition_contains_both_longitude_ranges
    box = Geocoder::Calculations.bounding_box([0, 179.9], 40, :units => :km)
    condition = Geocoder::Sql.within_bounding_box(
      *box, 'places.latitude', 'places.longitude')

    assert_match(/places\.longitude BETWEEN .* AND 180/, condition)
    assert_match(/places\.longitude BETWEEN -180 AND/, condition)
  end
end
