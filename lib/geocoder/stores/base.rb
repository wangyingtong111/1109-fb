module Geocoder
  module Store
    module Base

      ##
      # Is this object geocoded? (Does it have latitude and longitude?)
      #
      def geocoded?
        to_coordinates.compact.size == 2
      end

      ##
      # Coordinates [lat,lon] of the object.
      #
      def to_coordinates
        [:latitude, :longitude].map{ |i| send self.class.geocoder_options[i] }
      end

      ##
      # Calculate the distance from the object to an arbitrary point.
      # See Geocoder::Calculations.distance_between for ways of specifying
      # the point. Also takes a symbol specifying the units
      # (:mi or :km; can be specified in Geocoder configuration).
      #
      def distance_to(point, units = nil)
        units ||= self.class.geocoder_options[:units]
        return nil unless geocoded?
        Geocoder::Calculations.distance_between(
          to_coordinates, point, :units => units)
      end

      alias_method :distance_from, :distance_to

      ##
      # Calculate the bearing from the object to another point.
      # See Geocoder::Calculations.distance_between for
      # ways of specifying the point.
      #
      def bearing_to(point, options = {})
        options[:method] ||= self.class.geocoder_options[:method]
        return nil unless geocoded?
        Geocoder::Calculations.bearing_between(
          to_coordinates, point, options)
      end

      ##
      # Calculate the bearing from another point to the object.
      # See Geocoder::Calculations.distance_between for
      # ways of specifying the point.
      #
      def bearing_from(point, options = {})
        options[:method] ||= self.class.geocoder_options[:method]
        return nil unless geocoded?
        Geocoder::Calculations.bearing_between(
          point, to_coordinates, options)
      end

      ##
      # Look up coordinates and assign to +latitude+ and +longitude+ attributes
      # (or other as specified in +geocoded_by+). Returns coordinates (array).
      #
      def geocode
        fail
      end

      ##
      # Look up address and assign to +address+ attribute (or other as specified
      # in +reverse_geocoded_by+). Returns address (string).
      #
      def reverse_geocode
        fail
      end

      ##
      # Has an explicit location decision been recorded?
      #
      # The methods below form an opt-in layer for applications that want to
      # distinguish a confirmed location from a newly computed suggestion.
      # Existing +geocode+ behavior is unchanged unless the model enables one
      # of the location policies (for example
      # <tt>location_policy: :address_identity</tt>).
      def location_state
        load_geocoder_location_state
      end

      def location_identity
        location_state.identity
      end

      def location_source
        location_state.source
      end

      alias_method :coordinates_source, :location_source
      alias_method :geocode_source, :location_source

      def location_suggestion
        @geocoder_last_preview || location_state.suggestion
      end

      alias_method :geocode_suggestion, :location_suggestion

      def location_receipt
        location_state.receipt
      end

      alias_method :geocode_receipt, :location_receipt
      alias_method :last_geocode_receipt, :location_receipt

      def location_receipts
        location_state.history
      end

      alias_method :geocode_receipts, :location_receipts

      def location_receipts_for(status)
        location_state.receipts_for(status.to_sym)
      end

      alias_method :geocode_receipts_for, :location_receipts_for

      def location_suggestion_history
        location_state.suggestion_history
      end

      def geocode_lookup_count
        [location_state.lookup_count.to_i,
         geocoder_location_resolver.lookup_count.to_i].max
      end

      def geocode_identity_changed?
        current = geocoder_location_resolver.identity_for(
          current_geocoder_address,
          self
        )
        location_state.identity != current
      end

      alias_method :location_identity_changed?, :geocode_identity_changed?

      def location_confirmed?
        location_state.manual? || location_state.confirmed?
      end

      alias_method :manually_located?, :location_confirmed?
      alias_method :confirmed_location?, :location_confirmed?

      def manual_location?
        location_state.manual?
      end

      def location_automatic?
        location_state.automatic?
      end

      alias_method :automatic_location?, :location_automatic?

      def location_pending?
        suggestion = location_state.suggestion
        !!(suggestion && suggestion.pending?)
      end

      ##
      # Confirm coordinates supplied by a person. The source is preserved
      # independently from coordinates produced by a lookup.
      def confirm_location(coordinates, address: nil, source: :manual)
        address = current_geocoder_address if address.nil?
        state, receipt = geocoder_location_resolver.confirm(
          location_state,
          coordinates: coordinates,
          address: address,
          object: self,
          source: source
        )
        assign_geocoder_coordinates(state.coordinates)
        store_geocoder_location_state(state)
        receipt
      end

      alias_method :confirm_coordinates, :confirm_location
      alias_method :confirm_geocode, :confirm_location
      alias_method :assign_manual_location, :confirm_location

      ##
      # Compute and return a suggestion without changing coordinates, source,
      # or the persisted confirmed state.
      def geocode_preview(address = nil, force: false)
        address = current_geocoder_address if address.nil?
        suggestion = geocoder_location_resolver.preview(
          location_state,
          address: address,
          object: self,
          force: force
        )
        @geocoder_last_preview = suggestion
        suggestion
      end

      alias_method :preview_geocode, :geocode_preview
      alias_method :preview_location, :geocode_preview

      def geocode_preview_receipt
        suggestion = @geocoder_last_preview || location_state.suggestion
        suggestion && suggestion.receipt
      end

      alias_method :preview_geocode_receipt, :geocode_preview_receipt

      ##
      # Re-resolve only when the submitted address has a different business
      # identity than the confirmed location. Results are recorded as receipts;
      # an empty lookup leaves the old confirmed coordinates in place.
      def geocode_on_change(address = nil)
        address = current_geocoder_address if address.nil?
        state, receipt = geocoder_location_resolver.resolve(
          location_state,
          address: address,
          object: self
        )
        assign_geocoder_coordinates(state.coordinates) if receipt.adopted?
        store_geocoder_location_state(state)
        receipt.coordinates
      end

      alias_method :geocode_if_needed, :geocode_on_change
      alias_method :fetch_coordinates_if_changed, :geocode_on_change

      ##
      # Start an asynchronous suggestion. The returned request captures the
      # current state version so a later decision can invalidate its result.
      def start_geocode_suggestion(address = nil)
        address = current_geocoder_address if address.nil?
        @geocoder_pending_request = geocoder_location_resolver.start(
          location_state,
          address: address,
          object: self
        )
        store_geocoder_location_state(location_state)
        @geocoder_pending_request
      end

      alias_method :begin_geocode_suggestion, :start_geocode_suggestion
      alias_method :start_location_lookup, :start_geocode_suggestion

      ##
      # Read the directory for a started suggestion without applying it.
      def perform_geocode_suggestion(request = nil)
        request ||= @geocoder_pending_request
        raise ArgumentError, "no geocode suggestion to perform" unless request
        request.perform
        request.suggestion
      end

      alias_method :perform_location_lookup, :perform_geocode_suggestion

      ##
      # Finish a previously started suggestion. If a manual decision or a new
      # submitted address intervened, the result is only archived as stale.
      def finish_geocode_suggestion(request = nil, address: nil)
        request ||= @geocoder_pending_request
        raise ArgumentError, "no geocode suggestion to finish" unless request
        address = current_geocoder_address if address.nil?
        state, receipt = geocoder_location_resolver.finish(
          location_state,
          request,
          address: address,
          object: self
        )
        assign_geocoder_coordinates(state.coordinates) if receipt.adopted?
        store_geocoder_location_state(state)
        @geocoder_pending_request = nil if @geocoder_pending_request.equal?(request)
        receipt
      end

      alias_method :complete_geocode_suggestion, :finish_geocode_suggestion
      alias_method :finish_location_lookup, :finish_geocode_suggestion

      ##
      # Explicitly adopt an available suggestion.
      def accept_location_suggestion(suggestion = nil, address: nil)
        suggestion ||= @geocoder_last_preview || location_state.suggestion
        address = current_geocoder_address if address.nil?
        state, receipt = geocoder_location_resolver.accept(
          location_state,
          suggestion: suggestion,
          address: address,
          object: self
        )
        assign_geocoder_coordinates(state.coordinates) if receipt.adopted?
        store_geocoder_location_state(state)
        receipt
      end

      alias_method :adopt_location_suggestion, :accept_location_suggestion
      alias_method :accept_geocode_suggestion, :accept_location_suggestion
      alias_method :adopt_geocode_suggestion, :accept_location_suggestion

      def cancel_location_suggestion(suggestion = nil, address: nil)
        suggestion ||= @geocoder_last_preview || location_state.suggestion
        state, receipt = geocoder_location_resolver.cancel(
          location_state,
          suggestion: suggestion,
          address: address,
          object: self
        )
        store_geocoder_location_state(state)
        receipt
      end

      alias_method :cancel_geocode_suggestion, :cancel_location_suggestion
      alias_method :dismiss_location_suggestion, :cancel_location_suggestion
      alias_method :dismiss_geocode_suggestion, :cancel_location_suggestion

      def geocoder_location_policy?
        return true if location_state.manual?
        opts = self.class.geocoder_options
        !!(opts[:location_policy] ||
           opts[:geocode_policy] ||
           opts[:geocoding_policy] ||
           opts[:address_identity_policy] ||
           opts[:preserve_manual_location] ||
           opts[:preserve_manual] ||
           opts[:preserve_confirmed_location] ||
           opts[:only_geocode_on_change] ||
           opts[:only_on_address_change] ||
           opts[:geocode_on_change] ||
           opts[:skip_unchanged_address])
      end

      private # --------------------------------------------------------------

      def current_geocoder_address
        options = self.class.geocoder_options
        attribute = options[:user_address] || options[:coordinates]
        attribute ? send(attribute) : nil
      end

      def geocoder_location_resolver
        @geocoder_location_resolver ||= begin
          options = self.class.geocoder_options
          directory = options[:location_directory] ||
                      options[:local_directory] ||
                      options[:geocode_directory] ||
                      options[:directory]
          directory = __send__(directory) if directory.is_a?(Symbol) && respond_to?(directory)
          Geocoder::LocationResolver.new(
            directory: directory,
            identity: options[:location_identity] ||
                      options[:address_identity] ||
                      options[:identity] ||
                      options[:normalizer],
            query_options: geocoder_query_options
          )
        end
      end

      def geocoder_query_options
        options = self.class.geocoder_options
        [:lookup, :ip_lookup, :language, :params].each_with_object({}) do |key, hash|
          if options.has_key?(key)
            value = options[key]
            hash[key] = value.respond_to?(:call) ? value.call(self) : value
          end
        end
      end

      def assign_geocoder_coordinates(coordinates)
        coordinates = LocationCoordinates.extract(coordinates)
        return nil unless coordinates
        options = self.class.geocoder_options
        if options[:coordinates]
          value = coordinates.reverse
          __send__("#{options[:coordinates]}=", value)
        else
          __send__("#{options[:latitude]}=", coordinates[0])
          __send__("#{options[:longitude]}=", coordinates[1])
        end
        coordinates
      end

      def load_geocoder_location_state
        persisted = nil
        attribute = geocoder_location_state_attribute
        if attribute
          raw = __send__(attribute)
          persisted =
            if raw.is_a?(LocationState)
              raw
            else
              LocationState.from_json(raw)
            end
        end
        current = @geocoder_location_state if defined?(@geocoder_location_state)
        if current && persisted && persisted.version.to_i > current.version.to_i
          @geocoder_location_state = persisted
        elsif current
          @geocoder_location_state = current
        else
          @geocoder_location_state = persisted || LocationState.new
        end
        @geocoder_location_state
      end

      def store_geocoder_location_state(state)
        @geocoder_location_state = state
        attribute = geocoder_location_state_attribute
        if attribute
          raw = __send__(attribute)
          value =
            if raw.is_a?(Hash) || geocoder_json_attribute?(attribute)
              state.to_h
            else
              state.to_h.to_json
            end
          __send__("#{attribute}=", value)
        end
        store_geocoder_location_source(state)
        store_geocoder_location_status(state)
        state
      end

      def geocoder_location_state_attribute
        options = self.class.geocoder_options
        attribute = options[:location_state] ||
                    options[:geocoder_state] ||
                    options[:location_state_attribute] ||
                    options[:state_column]
        return attribute if attribute && geocoder_attribute_available?(attribute)
        if geocoder_attribute_available?(:geocoder_state)
          :geocoder_state
        end
      end

      def geocoder_location_source_attribute
        options = self.class.geocoder_options
        attribute = options[:location_source] ||
                    options[:coordinates_source] ||
                    options[:geocode_source]
        attribute if attribute && geocoder_attribute_available?(attribute)
      end

      def geocoder_location_status_attribute
        options = self.class.geocoder_options
        attribute = options[:location_status] ||
                    options[:geocode_status]
        attribute if attribute && geocoder_attribute_available?(attribute)
      end

      def geocoder_attribute_available?(attribute)
        attribute = attribute.to_s
        if self.class.respond_to?(:column_names)
          self.class.column_names.map(&:to_s).include?(attribute)
        elsif self.class.respond_to?(:fields)
          self.class.fields.keys.map(&:to_s).include?(attribute)
        else
          respond_to?(attribute.to_sym) && respond_to?("#{attribute}=".to_sym)
        end
      end

      def geocoder_json_attribute?(attribute)
        if self.class.respond_to?(:columns_hash) &&
           (column = self.class.columns_hash[attribute.to_s])
          [:json, :jsonb].include?(column.type)
        else
          false
        end
      end

      def store_geocoder_location_source(state)
        attribute = geocoder_location_source_attribute
        __send__("#{attribute}=", state.source && state.source.to_s) if attribute
      end

      def store_geocoder_location_status(state)
        attribute = geocoder_location_status_attribute
        receipt = state.receipt
        __send__("#{attribute}=", receipt && receipt.status.to_s) if attribute
      end

      ##
      # Look up geographic data based on object attributes (configured in
      # geocoded_by or reverse_geocoded_by) and handle the results with the
      # block (given to geocoded_by or reverse_geocoded_by). The block is
      # given two-arguments: the object being geocoded and an array of
      # Geocoder::Result objects).
      #
      def do_lookup(reverse = false)
        options = self.class.geocoder_options
        if reverse and options[:reverse_geocode]
          query = to_coordinates
        elsif !reverse and options[:geocode]
          query = send(options[:user_address])
        else
          return
        end

        query_options = [:lookup, :ip_lookup, :language, :params].inject({}) do |hash, key|
          if options.has_key?(key)
            val = options[key]
            hash[key] = val.respond_to?(:call) ? val.call(self) : val
          end
          hash
        end
        results = Geocoder.search(query, query_options)

        # execute custom block, if specified in configuration
        block_key = reverse ? :reverse_block : :geocode_block
        if custom_block = options[block_key]
          custom_block.call(self, results)

        # else execute block passed directly to this method,
        # which generally performs the "auto-assigns"
        elsif block_given?
          yield(self, results)
        end
      end
    end
  end
end
