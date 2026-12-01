require "geocoder/location_records"

module Geocoder
  ##
  # Coordinates the record's adopted location, the lookup directory, and the
  # suggestions produced by previews or asynchronous lookups.
  class LocationResolver
    attr_reader :directory, :lookup_count, :lookups

    def initialize(options = {}, &directory_block)
      if !options.is_a?(Hash)
        directory_block = options
        options = {}
      elsif !options.empty? &&
            (options.keys.map(&:to_sym) &
             [:directory, :local_directory, :identity, :address_identity,
              :query_options]).empty?
        directory_block = options
        options = {}
      end
      options = options.each_with_object({}) do |(key, value), result|
        result[key.to_sym] = value
      end
      @directory = options[:directory] || options[:local_directory] || directory_block
      @identity = options[:identity] || options[:address_identity]
      @query_options = options[:query_options] || {}
      @lookup_count = 0
      @lookups = []
      @sequence = 0
      @mutex = Mutex.new
    end

    def identity_for(address, object = nil)
      AddressIdentity.resolve(object, address, @identity)
    end

    def new_state(address: nil, coordinates: nil, source: nil, object: nil)
      LocationState.new(
        address: address,
        identity: identity_for(address, object),
        coordinates: coordinates,
        source: source
      )
    end

    ##
    # Record a manual confirmation. This is the only operation that changes a
    # location's source to +:manual+.
    def confirm(state, coordinates:, address:, object: nil, source: :manual,
                message: nil)
      coords = LocationCoordinates.extract(coordinates)
      raise ArgumentError, "manual location requires latitude and longitude" unless coords

      state = state || new_state(object: object)
      if state.suggestion
        state.suggestion.status = :stale
        state.suggestion.message ||= "superseded by manual confirmation"
        state.archive_suggestion(state.suggestion)
      end

      state.address = address
      state.identity = identity_for(address, object)
      state.coordinates = coords
      state.source = source && source.to_sym
      state.version = state.version.to_i + 1
      state.confirmed_at = Time.now.utc.to_s

      receipt = GeocodingReceipt.new(
        operation: :manual_confirmation,
        status: :manual_confirmed,
        address: state.address,
        identity: state.identity,
        coordinates: state.coordinates,
        source: state.source,
        version: state.version,
        message: message
      )
      remember(state, receipt)
      [state, receipt]
    end

    ##
    # Produce a suggestion without changing the adopted location, its source,
    # or the state version. If the submitted address has the same identity as
    # the confirmed location, no directory read is performed.
    def preview(state, address:, object: nil, force: false)
      state = state || new_state(object: object)
      identity = identity_for(address, object)
      if !force && state.geocoded? && state.identity == identity
        suggestion = LocationSuggestion.new(
          address: address,
          identity: identity,
          token: next_token(state, identity),
          version: state.version,
          source: state.source || :confirmed,
          status: :unchanged,
          coordinates: state.coordinates,
          message: "address identity is unchanged"
        )
        suggestion.instance_variable_set(:@receipt, GeocodingReceipt.new(
          operation: :preview,
          status: :unchanged,
          address: address,
          identity: identity,
          coordinates: state.coordinates,
          source: state.source,
          token: suggestion.token,
          version: state.version,
          suggestion: suggestion
        ))
        return suggestion
      end

      suggestion = build_suggestion(state, address, identity, :preview)
      request = suggestion_request(state, suggestion, address, identity,
                                   track_state: false)
      perform(request)
      status =
        if suggestion.available?
          :suggested
        elsif suggestion.empty?
          :empty
        elsif suggestion.error?
          :error
        else
          suggestion.status
        end
      receipt = GeocodingReceipt.new(
        operation: :preview,
        status: status,
        address: address,
        identity: identity,
        coordinates: suggestion.coordinates,
        source: suggestion.available? ? :lookup : state.source,
        token: suggestion.token,
        version: state.version,
        message: suggestion.message,
        suggestion: suggestion
      )
      suggestion.instance_variable_set(:@receipt, receipt)
      suggestion
    end

    ##
    # Resolve a submitted address. A confirmed location with the same identity
    # is reused without a lookup. Otherwise a successful lookup is adopted and
    # an empty/failed lookup leaves the old confirmed location intact.
    def resolve(state, address:, object: nil, force: false)
      state = state || new_state(object: object)
      identity = identity_for(address, object)

      if !force && state.geocoded? && state.identity == identity
        state.address = address if address
        receipt = GeocodingReceipt.new(
          operation: :lookup,
          status: :unchanged,
          address: address,
          identity: identity,
          coordinates: state.coordinates,
          source: state.source,
          version: state.version,
          message: "address identity is unchanged"
        )
        remember(state, receipt)
        return [state, receipt]
      end

      state.version = state.version.to_i + 1
      suggestion = build_suggestion(state, address, identity, :lookup)
      request = suggestion_request(state, suggestion, address, identity)
      perform(request)
      apply_suggestion(state, request, address, object)
      [state, state.receipt]
    end

    ##
    # Start a lookup without reading the directory yet.
    def start(state, address:, object: nil)
      state = state || new_state(object: object)
      identity = identity_for(address, object)
      state.version = state.version.to_i + 1
      suggestion = build_suggestion(state, address, identity, :lookup)
      state.suggestion = suggestion
      suggestion_request(state, suggestion, address, identity)
    end

    ##
    # Read the directory for a request. This method does not modify state.
    def perform(request)
      return request if request.performed?
      address = request.address
      result = directory_lookup(address)
      if request.state
        request.state.lookup_count = request.state.lookup_count.to_i + 1
      end
      suggestion = request.suggestion
      suggestion.coordinates = result[:coordinates]
      suggestion.status = result[:status]
      suggestion.message = result[:message]
      request.raw_result = result
      request.performed = true
      request
    end

    ##
    # Apply the result of a previously started request. If another decision
    # changed the state, or the submitted address no longer matches the
    # request, only an archived stale suggestion and receipt are produced.
    def finish(state, request, address: nil, object: nil)
      state = state || new_state(object: object)
      perform(request) unless request.performed?
      submitted_address = address.nil? ? request.address : address
      submitted_identity = identity_for(submitted_address, object)

      stale = request.version != state.version
      stale ||= submitted_identity != request.identity
      if stale
        request.suggestion.status = :stale
        request.suggestion.message ||= "superseded by a newer location decision"
        state.archive_suggestion(request.suggestion)
        receipt = GeocodingReceipt.new(
          operation: :lookup,
          status: :stale,
          address: submitted_address,
          identity: submitted_identity,
          coordinates: state.coordinates,
          source: state.source,
          token: request.token,
          version: state.version,
          message: request.suggestion.message,
          suggestion: request.suggestion
        )
        remember(state, receipt)
        return [state, receipt]
      end

      apply_suggestion(state, request, submitted_address, object)
      [state, state.receipt]
    end

    ##
    # Explicitly adopt an available suggestion. A stale or cancelled suggestion
    # is never allowed to replace the current confirmation.
    def accept(state, suggestion: nil, address: nil, object: nil)
      state = state || new_state(object: object)
      suggestion ||= state.suggestion
      unless suggestion
        receipt = receipt_for(state, :accept, :empty, address, nil, nil)
        remember(state, receipt)
        return [state, receipt]
      end

      submitted_address = address || suggestion.address
      submitted_identity = identity_for(submitted_address, object)
      stale = suggestion.version != state.version ||
              submitted_identity != suggestion.identity

      if stale
        suggestion.status = :stale
        suggestion.message ||= "suggestion is no longer current"
        state.archive_suggestion(suggestion)
        receipt = GeocodingReceipt.new(
          operation: :accept,
          status: :stale,
          address: submitted_address,
          identity: submitted_identity,
          coordinates: state.coordinates,
          source: state.source,
          token: suggestion.token,
          version: state.version,
          message: suggestion.message,
          suggestion: suggestion
        )
        remember(state, receipt)
        return [state, receipt]
      end

      if suggestion.cancelled?
        receipt = GeocodingReceipt.new(
          operation: :accept,
          status: :cancelled,
          address: submitted_address,
          identity: submitted_identity,
          coordinates: state.coordinates,
          source: state.source,
          token: suggestion.token,
          version: state.version,
          message: suggestion.message,
          suggestion: suggestion
        )
        remember(state, receipt)
        return [state, receipt]
      end

      if suggestion.stale?
        receipt = GeocodingReceipt.new(
          operation: :accept,
          status: :stale,
          address: submitted_address,
          identity: submitted_identity,
          coordinates: state.coordinates,
          source: state.source,
          token: suggestion.token,
          version: state.version,
          message: suggestion.message,
          suggestion: suggestion
        )
        remember(state, receipt)
        return [state, receipt]
      end

      if suggestion.error? || suggestion.pending?
        receipt = GeocodingReceipt.new(
          operation: :accept,
          status: suggestion.error? ? :error : :suggested,
          address: submitted_address,
          identity: submitted_identity,
          coordinates: state.coordinates,
          source: state.source,
          token: suggestion.token,
          version: state.version,
          message: suggestion.message,
          suggestion: suggestion
        )
        remember(state, receipt)
        return [state, receipt]
      end

      if suggestion.unchanged?
        receipt = GeocodingReceipt.new(
          operation: :accept,
          status: :unchanged,
          address: submitted_address,
          identity: submitted_identity,
          coordinates: state.coordinates,
          source: state.source,
          token: suggestion.token,
          version: state.version,
          message: suggestion.message,
          suggestion: suggestion
        )
        remember(state, receipt)
        return [state, receipt]
      end

      if suggestion.empty?
        receipt = GeocodingReceipt.new(
          operation: :accept,
          status: :empty,
          address: submitted_address,
          identity: submitted_identity,
          coordinates: state.coordinates,
          source: state.source,
          token: suggestion.token,
          version: state.version,
          message: suggestion.message,
          suggestion: suggestion
        )
        remember(state, receipt)
        return [state, receipt]
      end

      state.address = submitted_address
      state.identity = suggestion.identity
      state.coordinates = suggestion.coordinates
      state.source = :automatic
      state.version = state.version.to_i + 1
      suggestion.status = :adopted
      suggestion.message ||= "suggestion adopted"
      state.suggestion = suggestion
      state.confirmed_at = Time.now.utc.to_s

      receipt = GeocodingReceipt.new(
        operation: :accept,
        status: :adopted,
        address: state.address,
        identity: state.identity,
        coordinates: state.coordinates,
        source: state.source,
        token: suggestion.token,
        version: state.version,
        message: suggestion.message,
        suggestion: suggestion
      )
      remember(state, receipt)
      [state, receipt]
    end

    def cancel(state, suggestion: nil, address: nil, object: nil, message: nil)
      state = state || new_state(object: object)
      suggestion ||= state.suggestion
      suggestion ||= LocationSuggestion.new(
        address: address,
        identity: identity_for(address, object),
        token: next_token(state, identity_for(address, object)),
        version: state.version,
        status: :pending
      )
      suggestion.status = :cancelled
      suggestion.message = message || "suggestion cancelled"
      state.archive_suggestion(suggestion)
      state.version = state.version.to_i + 1

      receipt = GeocodingReceipt.new(
        operation: :cancel,
        status: :cancelled,
        address: address || suggestion.address,
        identity: identity_for(address || suggestion.address, object),
        coordinates: state.coordinates,
        source: state.source,
        token: suggestion.token,
        version: state.version,
        message: suggestion.message,
        suggestion: suggestion
      )
      remember(state, receipt)
      [state, receipt]
    end

    private # ----------------------------------------------------------------

    def build_suggestion(state, address, identity, source)
      LocationSuggestion.new(
        address: address,
        identity: identity,
        token: next_token(state, identity),
        version: state.version,
        source: source,
        status: :pending
      )
    end

    def suggestion_request(state, suggestion, address, identity,
                           track_state: true)
      LocationRequest.new(
        address: address,
        identity: identity,
        token: suggestion.token,
        version: state.version,
        suggestion: suggestion,
        resolver: self,
        state: track_state ? state : nil
      )
    end

    def apply_suggestion(state, request, address, object)
      suggestion = request.suggestion
      identity = identity_for(address, object)

      if suggestion.available?
        state.address = address
        state.identity = suggestion.identity
        state.coordinates = suggestion.coordinates
        state.source = :automatic
        state.version = state.version.to_i + 1
        state.confirmed_at = Time.now.utc.to_s
        suggestion.status = :adopted
        state.suggestion = suggestion
        status = :adopted
        message = suggestion.message || "coordinates adopted"
      elsif suggestion.empty?
        status = :empty
        message = suggestion.message || "no coordinates found"
        state.suggestion = suggestion
      elsif suggestion.error?
        status = :error
        message = suggestion.message || "lookup failed"
        state.suggestion = suggestion
      elsif suggestion.unchanged?
        status = :unchanged
        message = suggestion.message
      else
        status = :suggested
        message = suggestion.message
        state.suggestion = suggestion
      end

      receipt = GeocodingReceipt.new(
        operation: :lookup,
        status: status,
        address: address,
        identity: identity,
        coordinates: suggestion.coordinates || state.coordinates,
        source: suggestion.available? ? :automatic : state.source,
        token: suggestion.token,
        version: state.version,
        message: message,
        suggestion: suggestion
      )
      remember(state, receipt)
      suggestion.instance_variable_set(:@receipt, receipt)
      receipt
    end

    def directory_lookup(address)
      @mutex.synchronize do
        @lookup_count += 1
        @lookups << address
      end
      raw = call_directory(address, @query_options)
      coordinates = first_coordinates(raw)
      if coordinates
        { status: :available, coordinates: coordinates, raw: raw }
      else
        { status: :empty, coordinates: nil, raw: raw, message: "no coordinates found" }
      end
    rescue StandardError => error
      { status: :error, coordinates: nil, message: "#{error.class}: #{error.message}", error: error }
    end

    def call_directory(address, options)
      if @directory.respond_to?(:call)
        arity = @directory.arity
        return @directory.call(address) if arity == 1
        return @directory.call(address, options) if arity == 2 || arity < 0
        @directory.call
      elsif @directory.respond_to?(:lookup)
        @directory.lookup(address)
      elsif @directory.respond_to?(:coordinates)
        @directory.coordinates(address)
      elsif @directory.respond_to?(:[])
        @directory[address]
      elsif @directory.respond_to?(:search)
        @directory.search(address)
      else
        Geocoder.search(address, options)
      end
    end

    def first_coordinates(raw)
      return nil if raw.nil? || raw == false
      if raw.is_a?(Array)
        return raw if LocationCoordinates.valid?(raw)
        return nil if raw.empty?
        raw.each do |candidate|
          coordinates = LocationCoordinates.extract(candidate)
          return coordinates if coordinates
        end
        nil
      else
        LocationCoordinates.extract(raw)
      end
    end

    def next_token(state, identity)
      sequence = @mutex.synchronize do
        @sequence += 1
      end
      "#{state.version.to_i}:#{state.lookup_count.to_i}:#{sequence}:#{identity}"
    end

    def remember(state, receipt)
      state.receipt = receipt
      state.history << receipt
      receipt
    end

    def receipt_for(state, operation, status, address, identity, suggestion)
      GeocodingReceipt.new(
        operation: operation,
        status: status,
        address: address,
        identity: identity || identity_for(address),
        coordinates: state.coordinates,
        source: state.source,
        version: state.version,
        suggestion: suggestion
      )
    end
  end
end
