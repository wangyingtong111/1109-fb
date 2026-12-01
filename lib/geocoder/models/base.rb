module Geocoder

  ##
  # Methods for invoking Geocoder in a model.
  #
  module Model
    module Base
      LOCATION_OPTION_KEYS = [
        :location_policy,
        :geocode_policy,
        :geocoding_policy,
        :address_identity_policy,
        :location_state,
        :geocoder_state,
        :location_state_attribute,
        :state_column,
        :location_directory,
        :local_directory,
        :geocode_directory,
        :directory,
        :location_identity,
        :address_identity,
        :identity,
        :normalizer,
        :location_source,
        :coordinates_source,
        :geocode_source,
        :location_status,
        :geocode_status,
        :preserve_manual_location,
        :preserve_manual,
        :preserve_confirmed_location,
        :only_geocode_on_change,
        :only_on_address_change,
        :geocode_on_change,
        :skip_unchanged_address
      ].freeze

      def geocoder_options
        if defined?(@geocoder_options)
          @geocoder_options
        elsif superclass.respond_to?(:geocoder_options)
          superclass.geocoder_options || { }
        else
          { }
        end
      end

      def geocoded_by
        fail
      end

      def reverse_geocoded_by
        fail
      end

      private # ----------------------------------------------------------------

      def geocoder_location_options(options)
        LOCATION_OPTION_KEYS.each_with_object({}) do |key, result|
          result[key] = options[key] if options.key?(key)
        end
      end

      def geocoder_init(options)
        unless defined?(@geocoder_options)
          @geocoder_options = {}
          require "geocoder/stores/#{geocoder_file_name}"
          include Geocoder::Store.const_get(geocoder_module_name)
        end
        @geocoder_options.merge! options
      end
    end
  end
end
