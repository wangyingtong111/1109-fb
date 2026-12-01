require "json"
require "geocoder/address_identity"

module Geocoder
  module LocationCoordinates
    module_function

    def extract(value)
      case value
      when Array
        return nil if value.size < 2
        coordinates = [value[0], value[1]]
        valid?(coordinates) ? coordinates : nil
      when Hash
        coords = value[:coordinates] || value["coordinates"]
        return extract(coords) unless coords.nil?

        latitude = value[:latitude] || value["latitude"] || value[:lat] || value["lat"]
        longitude = value[:longitude] || value["longitude"] || value[:lon] || value["lon"]
        extract([latitude, longitude])
      else
        if value.respond_to?(:coordinates)
          extract(value.coordinates)
        elsif value.respond_to?(:latitude) && value.respond_to?(:longitude)
          extract([value.latitude, value.longitude])
        end
      end
    end

    def valid?(coordinates)
      coordinates.is_a?(Array) &&
        coordinates.size >= 2 &&
        !coordinates[0].nil? &&
        !coordinates[1].nil?
    end
  end

  ##
  # A possible location returned by a lookup. Suggestions are separate from
  # the location actually adopted by the record.
  class LocationSuggestion
    attr_reader :address, :identity, :token, :version, :source, :receipt
    attr_accessor :coordinates, :status, :message

    def initialize(address:, identity:, token:, version:, source: :lookup,
                   status: :pending, coordinates: nil, message: nil, receipt: nil)
      @address = address
      @identity = identity
      @token = token
      @version = version
      @source = source && source.to_sym
      @status = status && status.to_sym
      @coordinates = LocationCoordinates.extract(coordinates)
      @message = message
      @receipt = receipt
    end

    def available?
      [:available, :suggested].include?(status)
    end

    def to_coordinates
      coordinates
    end

    def pending?
      status == :pending
    end

    def adopted?
      status == :adopted
    end

    def empty?
      status == :empty
    end

    alias_method :not_found?, :empty?

    def cancelled?
      status == :cancelled
    end

    alias_method :canceled?, :cancelled?

    def stale?
      status == :stale
    end

    def error?
      status == :error
    end

    def unchanged?
      status == :unchanged
    end

    def to_h
      {
        "address" => address,
        "identity" => identity,
        "token" => token,
        "version" => version,
        "source" => source,
        "status" => status,
        "coordinates" => coordinates,
        "message" => message
      }
    end

    def self.from_h(hash)
      hash = symbolize_keys(hash)
      new(
        address: hash[:address],
        identity: hash[:identity],
        token: hash[:token],
        version: hash[:version],
        source: hash[:source],
        status: hash[:status],
        coordinates: hash[:coordinates],
        message: hash[:message]
      )
    end

    def self.symbolize_keys(hash)
      return {} if hash.nil?
      hash.each_with_object({}) do |(key, value), result|
        result[key.to_sym] = value
      end
    end
  end

  ##
  # The auditable result of a lookup, confirmation, cancellation, or adoption.
  class GeocodingReceipt
    attr_reader :operation, :status, :address, :identity, :coordinates, :source,
                :token, :version, :message, :suggestion

    def initialize(operation:, status:, address: nil, identity: nil,
                   coordinates: nil, source: nil, token: nil, version: nil,
                   message: nil, suggestion: nil)
      @operation = operation && operation.to_sym
      @status = status && status.to_sym
      @address = address
      @identity = identity
      @coordinates = LocationCoordinates.extract(coordinates)
      @source = source
      @token = token
      @version = version
      @message = message
      @suggestion = suggestion
    end

    def empty?
      status == :empty
    end

    def to_coordinates
      coordinates
    end

    alias_method :not_found?, :empty?

    def cancelled?
      status == :cancelled
    end

    alias_method :canceled?, :cancelled?

    def adopted?
      status == :adopted
    end

    def stale?
      status == :stale
    end

    def unchanged?
      status == :unchanged
    end

    def suggested?
      status == :suggested
    end

    def manual_confirmed?
      status == :manual_confirmed
    end

    def error?
      status == :error
    end

    def success?
      status == :adopted || status == :manual_confirmed || status == :unchanged
    end

    def to_h
      {
        "operation" => operation,
        "status" => status,
        "address" => address,
        "identity" => identity,
        "coordinates" => coordinates,
        "source" => source,
        "token" => token,
        "version" => version,
        "message" => message,
        "suggestion" => suggestion && suggestion.to_h
      }
    end

    def self.from_h(hash)
      hash = LocationSuggestion.symbolize_keys(hash)
      suggestion = hash[:suggestion]
      suggestion = LocationSuggestion.from_h(suggestion) if suggestion.is_a?(Hash)
      new(
        operation: hash[:operation],
        status: hash[:status],
        address: hash[:address],
        identity: hash[:identity],
        coordinates: hash[:coordinates],
        source: hash[:source],
        token: hash[:token],
        version: hash[:version],
        message: hash[:message],
        suggestion: suggestion
      )
    end
  end

  ##
  # A lookup that has been started but not yet applied. The token and version
  # make it safe to discard the result if another decision happened meanwhile.
  class LocationRequest
    attr_reader :address, :identity, :token, :version, :suggestion, :resolver,
                :state
    attr_accessor :performed, :raw_result

    def initialize(address:, identity:, token:, version:, suggestion:,
                   resolver:, state: nil)
      @address = address
      @identity = identity
      @token = token
      @version = version
      @suggestion = suggestion
      @resolver = resolver
      @state = state
      @performed = false
      @raw_result = nil
    end

    def pending?
      suggestion.pending?
    end

    def performed?
      performed
    end

    ##
    # Perform the directory read without adopting anything.
    def perform
      return self if performed?
      @raw_result = resolver.perform(self)
      @performed = true
      self
    end
  end

  ##
  # Serializable state for a record's confirmed location and its suggestions.
  class LocationState
    attr_accessor :address, :identity, :coordinates, :source, :version,
                  :suggestion, :receipt, :history, :suggestion_history,
                  :lookup_count, :confirmed_at

    def initialize(address: nil, identity: nil, coordinates: nil, source: nil,
                   version: 0, suggestion: nil, receipt: nil, history: [],
                   suggestion_history: [], lookup_count: 0, confirmed_at: nil)
      @address = address
      @identity = identity
      @coordinates = LocationCoordinates.extract(coordinates)
      @source = source && source.to_sym
      @version = version || 0
      @suggestion = suggestion
      @receipt = receipt
      @history = history || []
      @suggestion_history = suggestion_history || []
      @lookup_count = lookup_count || 0
      @confirmed_at = confirmed_at
    end

    def geocoded?
      LocationCoordinates.valid?(coordinates)
    end

    def to_coordinates
      coordinates
    end

    def manual?
      source == :manual
    end

    def automatic?
      source == :automatic || source == :auto || source == :geocoder
    end

    def confirmed?
      geocoded? && (manual? || source == :confirmed || source == :legacy)
    end

    def pending_suggestion
      suggestion if suggestion && (suggestion.pending? || suggestion.available?)
    end

    def receipts
      history
    end

    def receipts_for(status)
      status = status.to_sym if status.respond_to?(:to_sym)
      history.select { |item| item.status == status }
    end

    def archive_suggestion(value)
      if value && !suggestion_history.any? { |item| item.equal?(value) }
        suggestion_history << value
      end
      self.suggestion = nil if suggestion.equal?(value)
    end

    def to_h
      {
        "address" => address,
        "identity" => identity,
        "coordinates" => coordinates,
        "source" => source,
        "version" => version,
        "suggestion" => suggestion && suggestion.to_h,
        "receipt" => receipt && receipt.to_h,
        "history" => history.map(&:to_h),
        "suggestion_history" => suggestion_history.map(&:to_h),
        "lookup_count" => lookup_count,
        "confirmed_at" => confirmed_at
      }
    end

    def self.from_h(hash)
      return nil if hash.nil?
      hash = LocationSuggestion.symbolize_keys(hash)
      suggestion = hash[:suggestion]
      suggestion = LocationSuggestion.from_h(suggestion) if suggestion.is_a?(Hash)
      receipt = hash[:receipt]
      receipt = GeocodingReceipt.from_h(receipt) if receipt.is_a?(Hash)
      history = Array(hash[:history]).map do |item|
        item.is_a?(Hash) ? GeocodingReceipt.from_h(item) : item
      end
      suggestion_history = Array(hash[:suggestion_history]).map do |item|
        item.is_a?(Hash) ? LocationSuggestion.from_h(item) : item
      end
      new(
        address: hash[:address],
        identity: hash[:identity],
        coordinates: hash[:coordinates],
        source: hash[:source],
        version: hash[:version],
        suggestion: suggestion,
        receipt: receipt,
        history: history,
        suggestion_history: suggestion_history,
        lookup_count: hash[:lookup_count],
        confirmed_at: hash[:confirmed_at]
      )
    end

    def self.from_json(json)
      return nil if json.nil? || json == ""
      return from_h(json) if json.is_a?(Hash)
      from_h(JSON.parse(json))
    rescue JSON::ParserError
      nil
    end
  end
end
