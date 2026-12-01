module Geocoder
  module Calculations
    extend self

    ##
    # Compass point names, listed clockwise starting at North.
    #
    # If you want bearings named using more, fewer, or different points
    # override Geocoder::Calculations.COMPASS_POINTS with your own array.
    #
    COMPASS_POINTS = %w[N NE E SE S SW W NW]

    ##
    # Conversion factor: multiply by kilometers to get miles.
    #
    KM_IN_MI = 0.621371192

    ##
    # Conversion factor: multiply by nautical miles to get miles.
    #
    KM_IN_NM = 0.539957

    ##
    # Conversion factor: multiply by radians to get degrees.
    #
    DEGREES_PER_RADIAN = 57.2957795

    ##
    # Radius of the Earth, in kilometers.
    # Value taken from: http://en.wikipedia.org/wiki/Earth_radius
    #
    EARTH_RADII = {km: 6371.0}
    EARTH_RADII[:mi] = EARTH_RADII[:km] * KM_IN_MI
    EARTH_RADII[:nm] = EARTH_RADII[:km] * KM_IN_NM

    EARTH_RADIUS = EARTH_RADII[:km] # TODO: deprecate this constant (use `EARTH_RADII[:km]`)

    # Not a number constant
    NAN = defined?(::Float::NAN) ? ::Float::NAN : 0 / 0.0

    ##
    # Number of degrees in a full circle of longitude.
    #
    FULL_LONGITUDE_SPAN = 360.0

    ##
    # Returns true if all given arguments are valid latitude/longitude values.
    #
    def coordinates_present?(*args)
      args.each do |a|
        # note that Float::NAN != Float::NAN
        # still, this could probably be improved:
        return false if (!a.is_a?(Numeric) or a.to_s == "NaN")
      end
      true
    end

    ##
    # Distance spanned by one degree of latitude in the given units.
    #
    def latitude_degree_distance(units = nil)
      2 * Math::PI * earth_radius(units) / 360
    end

    ##
    # Distance spanned by one degree of longitude at the given latitude.
    # This ranges from around 69 miles at the equator to zero at the poles.
    #
    def longitude_degree_distance(latitude, units = nil)
      latitude_degree_distance(units) * Math.cos(to_radians(latitude))
    end

    ##
    # Return a longitude in the canonical interval [-180, 180). +180 and
    # -180 describe the same meridian and are both represented by -180.
    #
    # This method only examines a value. It never changes a stored point.
    #
    def normalize_longitude(longitude)
      value = longitude.to_f
      return value unless value.finite?
      normalized = ((value + 180.0) % FULL_LONGITUDE_SPAN) - 180.0
      normalized == -0.0 ? 0.0 : normalized
    end

    alias_method :canonical_longitude, :normalize_longitude
    alias_method :wrap_longitude, :normalize_longitude

    ##
    # True when two longitudes identify the same meridian. This makes
    # +180 and -180 equivalent without rewriting either stored value.
    #
    def longitude_equivalent?(longitude1, longitude2)
      return false unless coordinates_present?(longitude1, longitude2)
      normalize_longitude(longitude1) == normalize_longitude(longitude2)
    end

    ##
    # Shortest signed longitude difference, in degrees, in [-180, 180).
    #
    def longitude_delta(from, to)
      return NAN unless coordinates_present?(from, to)
      normalize_longitude(to.to_f - from.to_f)
    end

    alias_method :shortest_longitude_delta, :longitude_delta

    ##
    # Is +longitude+ inside the continuous longitude interval from +west+
    # to +east+? The interval may wrap across the 180th meridian and may be
    # expressed either with wrapped values (west > east) or with out-of-range
    # values (for example west=179.5, east=180.5).
    #
    def longitude_in_range?(longitude, west, east)
      return false unless coordinates_present?(longitude, west, east)

      raw_width = east.to_f - west.to_f
      return true if raw_width >= FULL_LONGITUDE_SPAN

      width = raw_width
      width += FULL_LONGITUDE_SPAN if width < 0.0

      delta = longitude_delta(west, longitude)
      delta += FULL_LONGITUDE_SPAN if delta < 0.0
      delta <= width
    end

    alias_method :longitude_in_bounds?, :longitude_in_range?
    alias_method :longitude_within?, :longitude_in_range?
    alias_method :within_longitude_range?, :longitude_in_range?

    ##
    # Split a bounding box longitude range into the one or two ranges that
    # actually have to be queried. The returned ranges are always in
    # increasing order and never require a caller to compare wrapped values.
    #
    # The argument may be either [west, east] or a full bounding box in the
    # [south, west, north, east] order returned by +bounding_box+.
    #
    def longitude_ranges(west, east = nil)
      if east.nil? && west.is_a?(Array)
        east = west[3]
        west = west[1]
      end
      return [] unless coordinates_present?(west, east)

      raw_width = east.to_f - west.to_f
      return [[-180.0, 180.0]] if raw_width >= FULL_LONGITUDE_SPAN

      canonical_west = normalize_longitude(west)
      canonical_east = normalize_longitude(east)
      width = canonical_east - canonical_west
      width += FULL_LONGITUDE_SPAN if width < 0.0

      if raw_width < 0.0 || canonical_west > canonical_east
        [[canonical_west, 180.0], [-180.0, canonical_east]]
      else
        [[canonical_west, canonical_east]]
      end
    end

    alias_method :bounding_box_longitude_ranges, :longitude_ranges

    ##
    # Return the bounding box as one or two ordinary boxes whose longitude
    # ranges never wrap. This is useful for services that can query only one
    # interval at a time.
    #
    def bounding_box_ranges(point, radius, options = {})
      box = bounding_box(point, radius, options)
      longitude_ranges(box).map { |west, east| [box[0], west, box[2], east] }
    end

    alias_method :bounding_boxes, :bounding_box_ranges

    ##
    # Is +point+ inside +bounds+? The bounds are in the same
    # [south, west, north, east] order returned by +bounding_box+.
    # Longitudes that cross the 180th meridian are handled as one
    # continuous interval.
    #
    def within_bounding_box?(point, bounds)
      return false unless bounds && bounds.size == 4

      lat, lon = extract_coordinates(point)
      return false unless coordinates_present?(lat, lon)

      south, west, north, east = bounds
      south, north = north, south if south > north
      lat >= south && lat <= north && longitude_in_range?(lon, west, east)
    end

    alias_method :in_bounding_box?, :within_bounding_box?
    alias_method :bounding_box_contains?, :within_bounding_box?

    ##
    # Distance between two points on Earth (Haversine formula).
    # Takes two points and an options hash.
    # The points are given in the same way that points are given to all
    # Geocoder methods that accept points as arguments. They can be:
    #
    # * an array of coordinates ([lat,lon])
    # * a geocodable address (string)
    # * a geocoded object (one which implements a +to_coordinates+ method
    #   which returns a [lat,lon] array
    #
    # The options hash supports:
    #
    # * <tt>:units</tt> - <tt>:mi</tt> or <tt>:km</tt>
    #   Use Geocoder.configure(:units => ...) to configure default units.
    #
    def distance_between(point1, point2, options = {})
      # convert to coordinate arrays
      point1 = extract_coordinates(point1)
      point2 = extract_coordinates(point2)

      # compute the shortest longitude delta before converting to radians
      dlon_degrees = longitude_delta(point1[1], point2[1])

      # convert degrees to radians
      point1 = to_radians(point1)
      point2 = to_radians(point2)

      # compute deltas
      dlat = point2[0] - point1[0]
      dlon = to_radians(dlon_degrees)

      a = (Math.sin(dlat / 2))**2 + Math.cos(point1[0]) *
          (Math.sin(dlon / 2))**2 * Math.cos(point2[0])
      c = 2 * Math.atan2( Math.sqrt(a), Math.sqrt(1-a))
      c * earth_radius(options[:units])
    end

    ##
    # Bearing between two points on Earth.
    # Returns a number of degrees from due north (clockwise).
    #
    # See Geocoder::Calculations.distance_between for
    # ways of specifying the points. Also accepts an options hash:
    #
    # * <tt>:method</tt> - <tt>:linear</tt> or <tt>:spherical</tt>;
    #   the spherical method is "correct" in that it returns the shortest path
    #   (one along a great circle) but the linear method is less confusing
    #   (returns due east or west when given two points with the same latitude).
    #   Use Geocoder.configure(:distances => ...) to configure calculation method.
    #
    # Based on: http://www.movable-type.co.uk/scripts/latlong.html
    #
    def bearing_between(point1, point2, options = {})

      # set default options
      options[:method] ||= Geocoder.config.distances
      options[:method] = :linear unless options[:method] == :spherical

      # convert to coordinate arrays
      point1 = extract_coordinates(point1)
      point2 = extract_coordinates(point2)

      # convert degrees to radians
      point1 = to_radians(point1)
      point2 = to_radians(point2)

      # compute deltas
      dlat = point2[0] - point1[0]
      dlon = point2[1] - point1[1]

      case options[:method]
      when :linear
        y = dlon
        x = dlat

      when :spherical
        y = Math.sin(dlon) * Math.cos(point2[0])
        x = Math.cos(point1[0]) * Math.sin(point2[0]) -
            Math.sin(point1[0]) * Math.cos(point2[0]) * Math.cos(dlon)
      end

      bearing = Math.atan2(x,y)
      # Answer is in radians counterclockwise from due east.
      # Convert to degrees clockwise from due north:
      (90 - to_degrees(bearing) + 360) % 360
    end

    ##
    # Translate a bearing (float) into a compass direction (string, eg "North").
    #
    def compass_point(bearing, points = COMPASS_POINTS)
      seg_size = 360.0 / points.size
      points[((bearing + (seg_size / 2)) % 360) / seg_size]
    end

    ##
    # Compute the geographic center (aka geographic midpoint, center of
    # gravity) for an array of geocoded objects and/or [lat,lon] arrays
    # (can be mixed). Any objects missing coordinates are ignored. Follows
    # the procedure documented at http://www.geomidpoint.com/calculation.html.
    #
    def geographic_center(points)

      # convert objects to [lat,lon] arrays and convert degrees to radians
      coords = points.map{ |p| to_radians(extract_coordinates(p)) }

      # convert to Cartesian coordinates
      x = []; y = []; z = []
      coords.each do |p|
        x << Math.cos(p[0]) * Math.cos(p[1])
        y << Math.cos(p[0]) * Math.sin(p[1])
        z << Math.sin(p[0])
      end

      # compute average coordinate values
      xa, ya, za = [x,y,z].map do |c|
        c.inject(0){ |tot,i| tot += i } / c.size.to_f
      end

      # convert back to latitude/longitude
      lon = Math.atan2(ya, xa)
      hyp = Math.sqrt(xa**2 + ya**2)
      lat = Math.atan2(za, hyp)

      # return answer in degrees
      to_degrees [lat, lon]
    end

    ##
    # Returns coordinates of the southwest and northeast corners of a box
    # with the given point at its center. The radius is the shortest distance
    # from the center point to any side of the box (the length of each side
    # is twice the radius).
    #
    # This is useful for finding corner points of a map viewport, or for
    # roughly limiting the possible solutions in a geo-spatial search
    # (ActiveRecord queries use it thusly).
    #
    # See Geocoder::Calculations.distance_between for
    # ways of specifying the point. Also accepts an options hash:
    #
    # * <tt>:units</tt> - <tt>:mi</tt> or <tt>:km</tt>.
    #   Use Geocoder.configure(:units => ...) to configure default units.
    #
    def bounding_box(point, radius, options = {})
      lat,lon = extract_coordinates(point)
      radius  = radius.to_f
      lat_delta = radius / latitude_degree_distance(options[:units])
      lon_delta = radius / longitude_degree_distance(lat, options[:units])

      west = normalize_longitude(lon - lon_delta)
      east = normalize_longitude(lon + lon_delta)
      if !lon_delta.finite? || lon_delta * 2 >= FULL_LONGITUDE_SPAN
        west = -180.0
        east = 180.0
      end

      [
        lat - lat_delta,
        west,
        lat + lat_delta,
        east
      ]
    end

    ##
    # Return both the actual distance and whether the point entered the
    # fast bounding-box candidate set. The point itself is never modified.
    #
    def distance_and_candidate(center, point, radius, options = {})
      units = (options[:units] || Geocoder.config.units).to_sym
      box = bounding_box(center, radius, :units => units)
      candidate = within_bounding_box?(point, box)
      {
        :distance => distance_between(center, point, :units => units),
        :candidate => candidate,
        :in_bounding_box => candidate,
        :within_bounding_box => candidate,
        :bounding_box => box
      }
    end

    ##
    # A nearest-point match. The original record is left untouched; distance
    # and candidate information are attached alongside it.
    #
    class NearestMatch
      attr_reader :record, :distance, :candidate, :business_id

      def initialize(record, distance, candidate, business_id)
        @record = record
        @distance = distance
        @candidate = candidate
        @business_id = business_id
      end

      def [](key)
        if record.is_a?(Hash)
          if record.key?(key)
            record[key]
          elsif record.key?(key.to_s)
            record[key.to_s]
          elsif key.respond_to?(:to_sym)
            record[key.to_sym]
          end
        elsif record.respond_to?(:[])
          record[key]
        end
      end

      def candidate?
        candidate
      end

      alias_method :in_bounding_box?, :candidate?
      alias_method :within_bounding_box?, :candidate?

      def method_missing(name, *args, &block)
        if record.is_a?(Hash) && (record.key?(name) || record.key?(name.to_s))
          record.key?(name) ? record[name] : record[name.to_s]
        elsif record.respond_to?(name)
          record.public_send(name, *args, &block)
        else
          super
        end
      end

      def respond_to_missing?(name, include_private = false)
        (record.is_a?(Hash) && (record.key?(name) || record.key?(name.to_s))) ||
          record.respond_to?(name, include_private) || super
      end
    end

    ##
    # Continuation token for +nearest_page+. It deliberately captures the
    # center, radius and units used by the current result set so a later page
    # does not quietly switch ranges.
    #
    NearestCursor = Struct.new(:center, :radius, :units, :options, :offset, :page)

    ##
    # One exact-filtered, stable page of nearest points.
    #
    NearestPage = Struct.new(:items, :page, :per_page, :total, :next_cursor)

    ##
    # Return records within +radius+ of +center+, closest first. Candidate
    # selection uses bounding_box (including a wrapped longitude interval);
    # the final inclusion test always uses the actual distance in the units
    # fixed for this call.
    #
    # Options:
    #
    # * :units          - unit used once for both radius and distance
    # * :min_radius     - optional inner radius
    # * :business_id    - field/proc used as the business identity
    # * :tie_breaker    - field/proc/true used when distances are equal
    # * :with_metadata  - return NearestMatch objects (default: false)
    # * :page, :per_page - slice only after exact filtering and stable sorting
    #
    def nearest(points, center, radius, options = {})
      units = (options[:units] || Geocoder.config.units).to_sym
      center_coordinates = extract_coordinates(center)
      return [] unless coordinates_present?(*center_coordinates)

      radius = radius.to_f
      min_radius = options.fetch(:min_radius, 0).to_f
      box = bounding_box(center_coordinates, radius, :units => units)
      verify_all = options.fetch(:verify_all, false)
      metadata = options.fetch(:with_metadata, false)
      entries = []

      each_with_index(points) do |point, index|
        coordinates = coordinates_from_record(point)
        next unless coordinates_present?(*coordinates)

        candidate = within_bounding_box?(coordinates, box)
        next if !candidate && !verify_all

        distance = distance_between(center_coordinates, coordinates, :units => units)
        next unless distance.finite?
        next if distance < min_radius || distance > radius

        entries << [
          point,
          distance,
          candidate,
          index,
          nearest_identity(point, options)
        ]
      end

      entries = sort_nearest_entries(entries, options)
      entries = deduplicate_nearest_entries(entries)

      if options[:page] || options[:per_page]
        page = (options[:page] || 1).to_i
        per_page = (options[:per_page] || entries.size).to_i
        per_page = 1 if per_page < 1
        offset = [page - 1, 0].max * per_page
        entries = entries.slice(offset, per_page) || []
      end

      if metadata
        entries.map { |entry|
          NearestMatch.new(entry[0], entry[1], entry[2], entry[4])
        }
      else
        entries.map { |entry| entry[0] }
      end
    end

    ##
    # Convenience form that always returns NearestMatch objects.
    #
    def nearest_with_metadata(points, center, radius, options = {})
      nearest(points, center, radius, options.merge(:with_metadata => true))
    end

    alias_method :nearby, :nearest

    ##
    # Return one page and a cursor for the next page. Passing the cursor back
    # reuses the center, radius and units from the first call. Pass
    # :refresh => true (and, if desired, a new center/radius) to start a new
    # range for a different region.
    #
    def nearest_page(points, center = nil, radius = nil, options = {})
      cursor = options[:cursor]
      refresh = options[:refresh]

      if cursor && !refresh
        center = cursor.center
        radius = cursor.radius
        options = cursor.options.merge(options)
        options[:units] = cursor.units
        offset = cursor.offset
        page = (cursor.page || 0) + 1
      else
        options = options.dup
        units = (options[:units] || Geocoder.config.units).to_sym
        options[:units] = units
        per_page = (options[:per_page] || 20).to_i
        per_page = 1 if per_page < 1
        page = (options[:page] || 1).to_i
        offset = [page - 1, 0].max * per_page
      end

      per_page = (options[:per_page] || 20).to_i
      per_page = 1 if per_page < 1
      page_options = options.merge(
        :page => nil, :per_page => nil, :with_metadata => true)
      all = nearest(points, center, radius, page_options)
      total = all.size
      items = all.slice(offset, per_page) || []
      next_cursor = if offset + per_page < total
        cursor_options = page_options.dup
        cursor_options.delete(:cursor)
        NearestCursor.new(center, radius.to_f, options[:units], cursor_options,
          offset + per_page, page)
      end

      NearestPage.new(items, page, per_page, total, next_cursor)
    end

    ##
    # Is +point+ within +radius+ of +center+ using actual (wrapped) distance?
    #
    def within_radius?(center, point, radius, options = {})
      units = (options[:units] || Geocoder.config.units).to_sym
      distance_between(center, point, :units => units) <= radius.to_f
    end

    private

    def coordinates_from_record(record)
      if record.is_a?(Hash)
        coordinates = record[:coordinates] || record["coordinates"]
        return extract_coordinates(coordinates) if coordinates

        lat = record.key?(:latitude) ? record[:latitude] :
          (record.key?("latitude") ? record["latitude"] :
            (record.key?(:lat) ? record[:lat] : record["lat"]))
        lon = record.key?(:longitude) ? record[:longitude] :
          (record.key?("longitude") ? record["longitude"] :
            (record.key?(:lon) ? record[:lon] : record["lon"]))
        return extract_coordinates([lat, lon]) unless lat.nil? && lon.nil?
      elsif record.respond_to?(:latitude) && record.respond_to?(:longitude)
        return extract_coordinates([record.latitude, record.longitude])
      elsif record.respond_to?(:lat) && record.respond_to?(:lon)
        return extract_coordinates([record.lat, record.lon])
      end

      extract_coordinates(record)
    end

    def nearest_identity(record, options)
      key = options[:business_id] || options[:business_number] ||
        options[:id_field] || options[:identity]
      return read_record_value(record, key) if key

      [:business_id, :business_number, :business_no, :id, :uid, :number,
        :code].each do |field|
        value = read_record_value(record, field)
        return value unless value.nil?
      end
      nil
    end

    def read_record_value(record, key)
      if key.respond_to?(:call)
        key.call(record)
      elsif record.is_a?(Hash)
        if record.key?(key)
          record[key]
        elsif record.key?(key.to_s)
          record[key.to_s]
        elsif key.respond_to?(:to_sym) && record.key?(key.to_sym)
          record[key.to_sym]
        end
      elsif record.respond_to?(key)
        record.public_send(key)
      end
    end

    def sort_nearest_entries(entries, options)
      entries.sort do |left, right|
        comparison = left[1] <=> right[1]
        comparison = compare_nearest_ties(left, right, options) if comparison == 0
        comparison = left[3] <=> right[3] if comparison == 0
        comparison
      end
    end

    def compare_nearest_ties(left, right, options)
      key = options.has_key?(:tie_breaker) ? options[:tie_breaker] : :business_id
      return 0 if key == false || key.nil?

      left_value = if key == true || key == :business_id
        left[4]
      else
        read_record_value(left[0], key)
      end
      right_value = if key == true || key == :business_id
        right[4]
      else
        read_record_value(right[0], key)
      end

      return 0 if left_value.nil? && right_value.nil?
      return 1 if left_value.nil?
      return -1 if right_value.nil?

      left_number = nearest_numeric_value(left_value)
      right_number = nearest_numeric_value(right_value)
      if !left_number.nil? && !right_number.nil?
        left_number <=> right_number
      elsif left_value.class == right_value.class && left_value.respond_to?(:<=>)
        left_value <=> right_value
      else
        left_value.to_s <=> right_value.to_s
      end
    end

    def nearest_numeric_value(value)
      if value.is_a?(Numeric)
        value
      elsif value.is_a?(String) && value =~ /\A-?\d+(?:\.\d+)?\z/
        value.to_f
      end
    end

    def deduplicate_nearest_entries(entries)
      seen = {}
      entries.select do |entry|
        identity = entry[4]
        if identity.nil?
          true
        elsif seen.key?(identity)
          false
        else
          seen[identity] = true
          true
        end
      end
    end

    def each_with_index(points)
      if points.is_a?(Hash)
        if coordinate_record_hash?(points)
          yield(points, 0)
        else
          points.each_with_index do |(business_id, value), index|
            if value.is_a?(Hash)
              record = value.dup
              record[:id] = business_id unless record.key?(:id) || record.key?('id')
            else
              record = { :id => business_id, :coordinates => value }
            end
            yield(record, index)
          end
        end
      elsif points.respond_to?(:each_with_index)
        points.each_with_index { |point, index| yield(point, index) }
      elsif points.respond_to?(:each)
        index = 0
        points.each do |point|
          yield(point, index)
          index += 1
        end
      else
        yield(points, 0)
      end
    end

    def coordinate_record_hash?(record)
      [:coordinates, :latitude, :longitude, :lat, :lon].any? do |key|
        record.key?(key) || record.key?(key.to_s)
      end
    end

    public

    ##
    # Random point within a circle of provided radius centered
    # around the provided point
    # Takes one point, one radius, and an options hash.
    # The points are given in the same way that points are given to all
    # Geocoder methods that accept points as arguments. They can be:
    #
    # * an array of coordinates ([lat,lon])
    # * a geocodable address (string)
    # * a geocoded object (one which implements a +to_coordinates+ method
    #   which returns a [lat,lon] array
    #
    # The options hash supports:
    #
    # * <tt>:units</tt> - <tt>:mi</tt> or <tt>:km</tt>
    #   Use Geocoder.configure(:units => ...) to configure default units.
    # * <tt>:seed</tt> - The seed for the random number generator
    def random_point_near(center, radius, options = {})
      random = Random.new(options[:seed] || Random.new_seed)

      # convert to coordinate arrays
      center = extract_coordinates(center)

      earth_circumference = 2 * Math::PI * earth_radius(options[:units])
      max_degree_delta =  360.0 * (radius / earth_circumference)

      # random bearing in radians
      theta = 2 * Math::PI * random.rand

      # random radius, use the square root to ensure a uniform
      # distribution of points over the circle
      r = Math.sqrt(random.rand) * max_degree_delta

      delta_lat, delta_long = [r * Math.cos(theta), r * Math.sin(theta)]
      [center[0] + delta_lat, center[1] + delta_long]
    end

    ##
    # Given a start point, heading (in degrees), and distance, provides
    # an endpoint.
    # The starting point is given in the same way that points are given to all
    # Geocoder methods that accept points as arguments. It can be:
    #
    # * an array of coordinates ([lat,lon])
    # * a geocodable address (string)
    # * a geocoded object (one which implements a +to_coordinates+ method
    #   which returns a [lat,lon] array
    #
    def endpoint(start, heading, distance, options = {})
      radius = earth_radius(options[:units])

      start = extract_coordinates(start)

      # convert degrees to radians
      start = to_radians(start)

      lat = start[0]
      lon = start[1]
      heading = to_radians(heading)
      distance = distance.to_f

      end_lat = Math.asin(Math.sin(lat)*Math.cos(distance/radius) +
                    Math.cos(lat)*Math.sin(distance/radius)*Math.cos(heading))

      end_lon = lon+Math.atan2(Math.sin(heading)*Math.sin(distance/radius)*Math.cos(lat),
                    Math.cos(distance/radius)-Math.sin(lat)*Math.sin(end_lat))

      to_degrees [end_lat, end_lon]
    end

    ##
    # Convert degrees to radians.
    # If an array (or multiple arguments) is passed,
    # converts each value and returns array.
    #
    def to_radians(*args)
      args = args.first if args.first.is_a?(Array)
      if args.size == 1
        args.first * (Math::PI / 180)
      else
        args.map{ |i| to_radians(i) }
      end
    end

    ##
    # Convert radians to degrees.
    # If an array (or multiple arguments) is passed,
    # converts each value and returns array.
    #
    def to_degrees(*args)
      args = args.first if args.first.is_a?(Array)
      if args.size == 1
        (args.first * 180.0) / Math::PI
      else
        args.map{ |i| to_degrees(i) }
      end
    end

    def distance_to_radians(distance, units = nil)
      distance.to_f / earth_radius(units)
    end

    def radians_to_distance(radians, units = nil)
      radians * earth_radius(units)
    end

    ##
    # Convert miles to kilometers.
    #
    def to_kilometers(mi)
      Geocoder.log(:warn, "DEPRECATION WARNING: Geocoder::Calculations.to_kilometers is deprecated and will be removed in Geocoder 1.5.0. Please multiply by MI_IN_KM instead.")
      mi * mi_in_km
    end

    ##
    # Convert kilometers to miles.
    #
    def to_miles(km)
      Geocoder.log(:warn, "DEPRECATION WARNING: Geocoder::Calculations.to_miles is deprecated and will be removed in Geocoder 1.5.0. Please multiply by KM_IN_MI instead.")
      km * KM_IN_MI
    end

    ##
    # Convert kilometers to nautical miles.
    #
    def to_nautical_miles(km)
      Geocoder.log(:warn, "DEPRECATION WARNING: Geocoder::Calculations.to_nautical_miles is deprecated and will be removed in Geocoder 1.5.0. Please multiply by KM_IN_NM instead.")
      km * KM_IN_NM
    end

    ##
    # Radius of the Earth in the given units (:mi or :km).
    # Use Geocoder.configure(:units => ...) to configure default units.
    #
    def earth_radius(units = nil)
      EARTH_RADII[units || Geocoder.config.units]
    end

    ##
    # Conversion factor: km to mi.
    #
    def km_in_mi
      Geocoder.log(:warn, "DEPRECATION WARNING: Geocoder::Calculations.km_in_mi is deprecated and will be removed in Geocoder 1.5.0. Please use the constant KM_IN_MI instead.")
      KM_IN_MI
    end

    ##
    # Conversion factor: km to nm.
    #
    def km_in_nm
      Geocoder.log(:warn, "DEPRECATION WARNING: Geocoder::Calculations.km_in_nm is deprecated and will be removed in Geocoder 1.5.0. Please use the constant KM_IN_NM instead.")
      KM_IN_NM
    end

    ##
    # Conversion factor: mi to km.
    #
    def mi_in_km
      Geocoder.log(:warn, "DEPRECATION WARNING: Geocoder::Calculations.mi_in_km is deprecated and will be removed in Geocoder 1.5.0. Please use 1.0 / KM_IN_MI instead.")
      1.0 / KM_IN_MI
    end

    ##
    # Conversion factor: nm to km.
    #
    def nm_in_km
      Geocoder.log(:warn, "DEPRECATION WARNING: Geocoder::Calculations.nm_in_km is deprecated and will be removed in Geocoder 1.5.0. Please use 1.0 / KM_IN_NM instead.")
      1.0 / KM_IN_NM
    end

    ##
    # Takes an object which is a [lat,lon] array, a geocodable string,
    # or an object that implements +to_coordinates+ and returns a
    # [lat,lon] array. Note that if a string is passed this may be a slow-
    # running method and may return nil.
    #
    def extract_coordinates(point)
      case point
      when Array
        if point.size == 2
          lat, lon = point
          if !lat.nil? && lat.respond_to?(:to_f) and
            !lon.nil? && lon.respond_to?(:to_f)
          then
            return [ lat.to_f, lon.to_f ]
          end
        end
      when String
        point = Geocoder.coordinates(point) and return point
      else
        if point.respond_to?(:to_coordinates)
          if Array === array = point.to_coordinates
            return extract_coordinates(array)
          end
        end
      end
      [ NAN, NAN ]
    end
  end
end
