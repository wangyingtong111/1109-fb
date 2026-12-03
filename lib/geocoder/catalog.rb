require 'digest'
require 'json'
require 'cgi'
require 'set'

module Geocoder
  ##
  # Version binding for business location catalogs.
  #
  # Business material is resolved against a *local location directory* whose
  # regional list can be replaced while a place name (for example "Plaza")
  # stays the same but points at a new physical location. A shareable cache
  # entry therefore cannot be identified by the visible address text alone:
  # the effective identity is the combination of
  #
  #   * the real business input (object text plus the business conditions /
  #     scope of the request, such as a region filter),
  #   * the supply path (the Geocoder lookup that produced the candidates),
  #   * the version provenance (directory + revision, normalization context
  #     and affected segment/branch).
  #
  # Calls that never declare a catalog version keep using the original
  # Geocoder cache key and are completely unaffected.
  #
  module Catalog
    KEY_SEPARATOR = '||geocoder_catalog|'.freeze
    RESULT_KEY_PREFIX = 'gcatalog/result'.freeze

    ##
    # Raised when a new directory configuration cannot be published. The
    # previous configuration stays in force because validation and building
    # happen before the live pointer is swapped.
    #
    class UpdateError < Geocoder::Error
    end

    class << self
      # Thread-local stack of bindings declared with {Catalog.bind}.
      def stack
        Thread.current[:geocoder_catalog_binding_stack] ||= []
      end

      def current
        stack.last
      end

      ##
      # Declare a catalog binding for the duration of the block:
      #
      #   Geocoder::Catalog.bind(directory: 'regions', version: 'v1') do
      #     Geocoder.coordinates('Plaza')
      #   end
      #
      # Without a block the binding is pushed imperatively; pair it with
      # {Catalog.pop}.
      #
      def bind(declaration = {}, &block)
        binding = declaration.is_a?(Binding) ? declaration : Binding.new(declaration || {})
        stack.push(binding)
        if block_given?
          begin
            yield(binding)
          ensure
            stack.pop
          end
        else
          binding
        end
      end

      alias_method :with_catalog, :bind
      alias_method :using, :bind

      def push(binding)
        stack.push(binding.is_a?(Binding) ? binding : Binding.new(binding))
      end

      def pop
        stack.pop
      end

      ##
      # Resolve the effective binding for a Geocoder query option hash.
      # Precedence is: explicit per-call options, then the enclosing
      # {Catalog.bind} context, then global `Geocoder.config[:catalog]`.
      # Returns +nil+ when no catalog version was declared, which leaves the
      # legacy cache path untouched.
      #
      def binding_for(options = {}, query = nil)
        options ||= {}
        attrs = {}
        sources = []

        config_decl = Geocoder.config[:catalog] if Geocoder.respond_to?(:config)
        if config_decl
          sources << :config
          merge_declaration(attrs, config_decl)
        end
        if (context = current)
          sources << :context
          merge_declaration(attrs, context.to_h)
        end
        explicit = extract_declaration(options)
        if explicit
          sources << :options
          merge_declaration(attrs, explicit)
        end

        return nil if sources.empty? || attrs.empty?

        attrs['source'] ||= query.lookup.handle.to_s if query && query.respond_to?(:lookup) && query.lookup
        Binding.new(attrs)
      end

      ##
      # Append the catalog identity token to a legacy cache key. The result
      # is idempotent: any previous catalog suffix is replaced by the current
      # binding's token.
      #
      def with_binding(key, binding)
        key = key.to_s
        return key if binding.nil?
        if (index = key.index(KEY_SEPARATOR))
          key = key[0...index]
        end
        "#{key}#{KEY_SEPARATOR}#{binding.key_token}"
      end

      def parse_key_token(token)
        token.to_s.split(';').each_with_object({}) do |part, hash|
          name, value = part.split('=', 2)
          hash[name] = CGI.unescape(value.to_s)
        end
      end

      ##
      # Process-local version-bound result cache with a scope index used for
      # precise directory revocation.
      #
      def store
        @store ||= ResultStore.new
      end

      ##
      # Clear all version-bound caches, receipts and published directories.
      # Intended for tests and isolated batch runs.
      #
      def reset!
        @store = ResultStore.new
        @receipts = {}
        @directories = {}
        stack.clear
      end

      ##
      # Run a Geocoder lookup through the version-bound result cache. The
      # loader performs the real supply-path read exactly once per binding
      # identity and business object.
      #
      def execute(query, binding, &loader)
        object = query.respond_to?(:sanitized_text) ? query.sanitized_text : query.text.to_s
        key = binding.result_key(object)
        entry = store.fetch(key, binding, object, complete: binding.full_list?) do
          loader.call
        end
        entry.results.each do |result|
          result.cache_hit = true if entry.cached? && result.respond_to?(:cache_hit=)
        end
        entry.results
      end

      ##
      # Remove every cached result belonging to the given catalog scope.
      # Omitted filters are wildcards. Only keys whose binding matches are
      # touched; other directories, versions, normalizers or segments keep
      # their entries.
      #
      def revoke(directory: nil, version: nil, segment: nil, normalizer: nil, source: nil)
        matcher = scope_matcher(directory, version, segment, normalizer, source)
        removed = store.revoke { |entry| matcher.call(entry.binding) }
        sweep_geocoder_cache(matcher)
        removed
      end

      ##
      # Revoke a whole published directory (one version or every version).
      #
      def revoke_directory(directory, version = nil)
        removed = revoke(directory: directory, version: version)
        if version
          directories[directory.to_s]&.delete(version.to_s)
        else
          directories.delete(directory.to_s)
        end
        removed
      end

      ##
      # Withdraw one segment/branch of a published directory and drop only the
      # cache entries that referenced that branch.
      #
      def revoke_segment(directory, version, segment)
        version_record = version(directory, version)
        version_record&.revoke_segment(segment)
        revoke(directory: directory, version: version, segment: segment)
      end

      ##
      # Publish a new directory configuration. A {DirectoryVersion} is built
      # and validated before the live pointer changes, so a failure leaves the
      # previously published configuration usable.
      #
      def publish(directory, version, spec = {})
        record = DirectoryVersion.new(directory, version, spec)
        directories[directory.to_s] ||= {}
        directories[directory.to_s][version.to_s] = record
        record
      rescue UpdateError
        raise
      rescue StandardError => error
        Geocoder.log(:warn,
          "Geocoder catalog publish failed for #{directory}@#{version}: #{error.class}: #{error.message}; " \
          'keeping the previous configuration') if Geocoder.respond_to?(:log)
        raise UpdateError, "catalog update failed for #{directory}@#{version}: #{error.message}"
      end

      alias_method :update_directory, :publish

      def version(directory, version)
        directories.dig(directory.to_s, version.to_s)
      end

      def directories
        @directories ||= {}
      end

      ##
      # Freeze the candidate list actually used by a business confirmation.
      # The receipt keeps its own candidate snapshots and constraint snapshot,
      # so later directory updates (normalization changes or segment
      # withdrawals) never rewrite an already issued confirmation.
      #
      def confirm(object, results, binding:, selected: nil, constraints: nil)
        resolved_binding = binding.is_a?(Binding) ? binding : Binding.new(binding || {})
        candidates = results.each_with_index.map do |result, index|
          Candidate.from_result(result, resolved_binding, object, index)
        end
        selected_id = resolve_selected_id(selected, candidates, results)
        config_snapshot = version(resolved_binding.directory, resolved_binding.version)&.snapshot
        normalized_constraints =
          if constraints.nil?
            resolved_binding.conditions
          else
            Binding.new(
              directory: resolved_binding.directory,
              version: resolved_binding.version,
              conditions: constraints
            ).conditions
          end
        receipt = Receipt.new(
          object: object,
          binding: resolved_binding,
          candidates: candidates,
          selected_id: selected_id,
          constraints: normalized_constraints,
          config_snapshot: config_snapshot
        )
        receipts[receipt.id] = receipt
        receipt
      end

      def receipt(id)
        receipts[id]
      end

      def receipts
        @receipts ||= {}
      end

      ##
      # Explain why each candidate of an old confirmation is (or is not)
      # available under a new directory configuration.
      #
      def explain(receipt, new_config)
        Explanation.explain(receipt, coerce_version(receipt, new_config))
      end

      def candidate_id(binding, object, candidate, index)
        raw = candidate.respond_to?(:data) ? candidate.data : candidate
        if raw.is_a?(Hash)
          explicit = raw['id'] || raw['place_id'] || raw['code'] || raw[:id]
          return explicit.to_s unless explicit.nil? || explicit.to_s.empty?
          material = canonical_json(raw)
        else
          material = raw.inspect
        end
        Digest::SHA256.hexdigest(
          [binding.fingerprint, object.to_s, index.to_s, material].join("\n")
        )[0, 16]
      end

      private

      def merge_declaration(attrs, declaration)
        return if declaration.nil?
        if declaration.is_a?(Binding)
          declaration.to_h.each { |key, value| attrs[key.to_s] = value }
        elsif declaration.is_a?(Hash)
          declaration.each { |key, value| attrs[key.to_s] = value }
        end
      end

      def extract_declaration(options)
        declaration = {}
        if (catalog = options[:catalog] || options['catalog'])
          if catalog.is_a?(Binding)
            return catalog.to_h
          elsif catalog.is_a?(Hash)
            catalog.each { |key, value| declaration[key.to_s] = value }
          end
        end
        map = {
          catalog_version: 'version', directory_version: 'version', version: 'version',
          catalog_directory: 'directory', directory: 'directory', directory_name: 'directory',
          catalog_normalizer: 'normalizer', normalizer_context: 'normalizer', normalization: 'normalizer',
          catalog_scope: 'scope', scope: 'scope',
          catalog_segment: 'segment', segment: 'segment',
          catalog_conditions: 'conditions', conditions: 'conditions', constraints: 'conditions'
        }
        map.each do |option_key, binding_key|
          value = options[option_key]
          value = options[option_key.to_s] if value.nil?
          declaration[binding_key] = value unless value.nil?
        end
        declaration.empty? ? nil : declaration
      end

      def scope_matcher(directory, version, segment, normalizer, source)
        ->(binding) do
          (!directory || binding.directory == directory.to_s) &&
            (!version || binding.version == version.to_s) &&
            (!segment || binding.segment == segment.to_s) &&
            (!normalizer || binding.normalizer == normalizer.to_s) &&
            (!source || binding.source == source.to_s)
        end
      end

      def sweep_geocoder_cache(matcher)
        cache_store = Geocoder.config[:cache] if Geocoder.respond_to?(:config)
        return unless cache_store
        cache = Geocoder::Cache.new(cache_store, Geocoder.config[:cache_options] || {})
        service = cache.send(:store_service)
        return unless service.respond_to?(:keys)
        service.keys.each do |key|
          next unless key.is_a?(String) && key.include?(KEY_SEPARATOR)
          token = key.split(KEY_SEPARATOR, 2).last
          parsed = parse_key_token(token)
          fake_binding = Binding.new(
            directory: parsed['d'], version: parsed['v'], normalizer: parsed['n'],
            scope: parsed['s'], segment: parsed['seg'], source: parsed['src']
          )
          service.remove(key) if matcher.call(fake_binding)
        end
      rescue StandardError => error
        Geocoder.log(:debug, "Geocoder catalog cache sweep skipped: #{error.class}: #{error.message}") if Geocoder.respond_to?(:log)
      end

      def resolve_selected_id(selected, candidates, results)
        return nil if selected.nil?
        return selected.id if selected.is_a?(Candidate)
        return selected.to_s if selected.respond_to?(:catalog_id)
        if selected.is_a?(Integer)
          return candidates[selected]&.id || selected.to_s
        end
        if selected.respond_to?(:data)
          match = candidates.find { |candidate| candidate.data == selected.data }
          return match.id if match
          coords = safe_coordinates(selected)
          match = candidates.find { |candidate| candidate.coordinates == coords }
          return match.id if match
        end
        selected.to_s
      end

      def safe_coordinates(result)
        result.respond_to?(:coordinates) ? Array(result.coordinates) : nil
      rescue StandardError
        nil
      end

      def coerce_version(receipt, new_config)
        return new_config if new_config.is_a?(DirectoryVersion)
        if new_config.is_a?(String) || new_config.is_a?(Symbol)
          return version(receipt.binding.directory, new_config)
        end
        if new_config.is_a?(Hash)
          directory = new_config['directory'] || new_config[:directory] || receipt.binding.directory
          ver = new_config['version'] || new_config[:version] || receipt.binding.version
          existing = version(directory, ver)
          return existing if existing
          return DirectoryVersion.new(directory, ver, new_config)
        end
        nil
      end

      def canonical_json(value)
        JSON.generate(canonicalize(value))
      end

      def canonicalize(value)
        case value
        when Hash
          value.keys.sort_by(&:to_s).each_with_object({}) do |key, hash|
            hash[key.to_s] = canonicalize(value[key])
          end
        when Array
          value.map { |item| canonicalize(item) }
        else
          value
        end
      end
    end

    ##
    # Immutable shareable identity of one catalog resolution.
    #
    class Binding
      attr_reader :directory, :version, :source, :normalizer, :scope, :segment, :conditions

      def initialize(attributes = {})
        attributes = {} if attributes.nil?
        attributes = attributes.to_h if attributes.is_a?(Binding)
        unless attributes.respond_to?(:each_pair)
          raise ArgumentError, 'catalog binding attributes must be a Hash'
        end
        attrs = attributes.each_with_object({}) { |(key, value), hash| hash[key.to_s] = value }

        @directory = name_value(attrs['directory'] || attrs['catalog'] || 'local')
        @version = attrs['version'].nil? ? nil : attrs['version'].to_s
        @source = attrs['source'].nil? || attrs['source'].to_s.empty? ? nil : attrs['source'].to_s
        @normalizer = name_value(attrs['normalizer'] || attrs['normalization'] || 'default')
        @scope = name_value(attrs['scope'] || 'all')
        @segment = attrs['segment'].nil? || attrs['segment'].to_s.empty? ? nil : attrs['segment'].to_s
        @conditions = normalize_conditions(attrs['conditions'] || attrs['constraints'])
        @fingerprint = Digest::SHA256.hexdigest(canonical_identity)[0, 16]
        freeze
      end

      def fingerprint; @fingerprint; end

      def full_list?
        scope == 'all' && conditions.empty?
      end

      def scope_index
        "#{directory}\u0000#{version || 'unspecified'}"
      end

      def key_token
        token = +"d=#{escape(directory)};v=#{escape(version || 'unspecified')}"
        token << ";n=#{escape(normalizer)};s=#{escape(scope)}"
        token << ";seg=#{escape(segment)}" if segment
        token << ";src=#{escape(source)}" if source
        token << ";fp=#{fingerprint}"
        token
      end

      def result_key(object)
        "gcatalog/result/#{Digest::SHA256.hexdigest(object.to_s)}#{Catalog::KEY_SEPARATOR}#{key_token}"
      end

      def to_h
        {
          'directory' => directory,
          'version' => version,
          'source' => source,
          'normalizer' => normalizer,
          'scope' => scope,
          'segment' => segment,
          'conditions' => conditions.dup
        }
      end

      def ==(other)
        other.is_a?(Binding) && fingerprint == other.fingerprint
      end
      alias_method :eql?, :==

      def hash
        fingerprint.hash
      end

      private

      def canonical_identity
        Catalog.send(:canonical_json,
          'directory' => directory,
          'version' => version,
          'source' => source,
          'normalizer' => normalizer,
          'scope' => scope,
          'segment' => segment,
          'conditions' => conditions
        )
      end

      def name_value(value)
        value.to_s.strip
      end

      def normalize_conditions(value)
        return {} if value.nil?
        if value.respond_to?(:each_pair)
          value.each_with_object({}) do |(key, val), hash|
            next if val.nil? || (val.respond_to?(:empty?) && val.empty?)
            hash[key.to_s] = val.to_s
          end.freeze
        else
          raise ArgumentError, 'catalog conditions must be a Hash'
        end
      end

      def escape(value)
        CGI.escape(value.to_s)
      end
    end

    ##
    # One independently verifiable candidate with its catalog provenance.
    #
    class Candidate
      attr_reader :id, :label, :coordinates, :data, :provenance

      def initialize(id:, coordinates:, data:, provenance:, label: nil)
        @id = id.to_s
        @coordinates = coordinates
        @data = data
        @provenance = provenance.freeze
        @label = label
        freeze
      end

      def self.from_result(result, binding, object, index)
        raw = result.respond_to?(:data) ? result.data : result
        raw = raw.respond_to?(:to_h) ? raw.to_h : raw
        coordinates = extract_coordinates(result, raw)
        label = raw['name'] || raw['title'] || raw['label'] || raw['address'] || raw['street']
        provenance = {
          directory: binding.directory,
          version: binding.version,
          normalizer: binding.normalizer,
          scope: binding.scope,
          segment: raw['segment'] || raw['branch'] || raw['region'] || raw['area'] || binding.segment,
          source: binding.source,
          object: object.to_s,
          index: index
        }
        new(
          id: Catalog.candidate_id(binding, object, raw, index),
          coordinates: coordinates,
          data: raw,
          provenance: provenance,
          label: label.to_s
        )
      end

      def to_h
        {
          id: id,
          label: label,
          coordinates: coordinates,
          data: data,
          provenance: provenance
        }
      end

      private

      def self.extract_coordinates(result, raw)
        if result.respond_to?(:coordinates)
          coords = result.coordinates rescue nil
          return Array(coords) unless coords.nil?
        end
        if raw.is_a?(Hash)
          return Array(raw['coordinates']) if raw['coordinates']
          if raw['latitude'] || raw['lat']
            [raw['latitude'] || raw['lat'], raw['longitude'] || raw['lng'] || raw['lon']]
          end
        end
        nil
      end
    end

    ##
    # Frozen confirmation receipt: the candidate set and constraints as they
    # were when the business choice was confirmed.
    #
    class Receipt
      attr_reader :id, :object, :binding, :candidates, :selected_id, :constraints,
                  :confirmed_at, :config_snapshot

      def initialize(object:, binding:, candidates:, selected_id:, constraints:, config_snapshot:)
        @id = "receipt-#{Digest::SHA256.hexdigest("#{object}\u0000#{binding.fingerprint}\u0000#{Time.now.to_f}")[0, 16]}"
        @object = object.to_s
        @binding = binding
        @candidates = candidates.dup.freeze
        @selected_id = selected_id.nil? ? nil : selected_id.to_s
        @constraints = (constraints || {}).dup.freeze
        @config_snapshot = config_snapshot
        @confirmed_at = Time.now
      end

      def selected
        candidates.find { |candidate| candidate.id == selected_id }
      end

      def stale_against?(new_config)
        explanation = Catalog.explain(self, new_config)
        explanation.any? { |item| item[:status] == :unavailable }
      end

      def explain(new_config)
        Catalog.explain(self, new_config)
      end
    end

    ##
    # A published directory revision with its normalization policy and
    # segment/entry tables.
    #
    class DirectoryVersion
      attr_reader :directory, :version, :normalizer, :segments, :entries, :published_at, :spec

      def initialize(directory, version, spec = {})
        spec = {} if spec.nil?
        unless spec.respond_to?(:each_pair)
          raise ArgumentError, 'directory spec must be a Hash'
        end
        @directory = directory.to_s
        @version = version.to_s
        @spec = spec
        @normalizer = string_value(spec['normalizer'] || spec[:normalizer] || 'default')
        @segments = normalize_segments(spec['segments'] || spec[:segments])
        @entries = normalize_entries(spec['entries'] || spec[:entries])
        @published_at = Time.now
        validate!
      end

      def revoke_segment(segment)
        segment = segment.to_s
        @segments[segment] ||= {}
        @segments[segment]['revoked'] = true
      end

      def segment_revoked?(segment)
        return false if segment.nil? || segment.to_s.empty?
        info = @segments[segment.to_s]
        info.nil? || info['revoked'] == true
      end

      def entry(id)
        @entries[id.to_s]
      end

      def entry_for_coordinates(coordinates)
        target = Array(coordinates).map(&:to_s)
        @entries.values.find do |data|
          Array(data['coordinates']).map(&:to_s) == target ||
            [data['latitude'], data['longitude']].map(&:to_s) == target
        end
      end

      def snapshot
        {
          'directory' => directory,
          'version' => version,
          'normalizer' => normalizer,
          'segments' => deep_dup(@segments),
          'entries' => deep_dup(@entries)
        }
      end

      private

      def validate!
        raise UpdateError, 'directory version requires a version' if version.nil? || version.empty?
        raise UpdateError, 'directory requires a name' if directory.empty?
      end

      def string_value(value)
        value.to_s
      end

      def normalize_segments(value)
        result = {}
        case value
        when nil
          {}
        when Array
          value.each { |segment| result[segment.to_s] = { 'revoked' => false } }
        when Hash
          value.each do |id, info|
            result[id.to_s] =
              if info == true
                { 'revoked' => true }
              elsif info == false
                { 'revoked' => false }
              elsif info.is_a?(Hash)
                info.each_with_object({}) { |(k, v), hash| hash[k.to_s] = v }
              else
                { 'revoked' => false, 'name' => info.to_s }
              end
          end
        else
          raise UpdateError, 'directory segments must be an Array or Hash'
        end
        result
      end

      def normalize_entries(value)
        result = {}
        case value
        when nil
          {}
        when Array
          value.each do |entry|
            data = entry.respond_to?(:to_h) ? entry.to_h : entry
            data = stringify(data) if data.is_a?(Hash)
            id = data['id'] || data['place_id'] || data['code']
            raise UpdateError, 'catalog entries must declare an id' if id.nil?
            result[id.to_s] = data
          end
        when Hash
          value.each do |id, entry|
            data = entry.respond_to?(:to_h) ? entry.to_h : entry
            data = stringify(data) if data.is_a?(Hash)
            result[id.to_s] = data.is_a?(Hash) ? data.merge('id' => id.to_s) : { 'id' => id.to_s, 'value' => data }
          end
        else
          raise UpdateError, 'directory entries must be an Array or Hash'
        end
        result
      end

      def stringify(hash)
        hash.each_with_object({}) { |(k, v), result| result[k.to_s] = v }
      end

      def deep_dup(value)
        case value
        when Hash
          value.each_with_object({}) { |(k, v), hash| hash[k] = deep_dup(v) }
        when Array
          value.map { |item| deep_dup(item) }
        else
          value
        end
      end
    end

    ##
    # Produces a business-readable explanation for candidate availability
    # across catalog configurations.
    #
    module Explanation
      extend self

      def explain(receipt, new_version)
        receipt.candidates.map { |candidate| explain_candidate(receipt, candidate, new_version) }
      end

      def explain_candidate(receipt, candidate, new_version)
        reasons = []
        status = :available
        old_provenance = candidate.provenance
        old_snapshot = receipt.config_snapshot || {}
        old_normalizer = old_snapshot['normalizer'] || receipt.binding.normalizer

        if new_version.nil?
          status = :unavailable
          reasons << reason(:directory_version_absent,
            "目录 #{receipt.binding.directory}@#{receipt.binding.version} 在新配置中不存在",
            directory: receipt.binding.directory, version: receipt.binding.version)
          return build(candidate, status, reasons)
        end

        if old_normalizer != new_version.normalizer
          reasons << reason(:normalization_changed,
            "归一语境由 #{old_normalizer} 变为 #{new_version.normalizer}，旧名称身份按新策略可能合并或改写",
            from: old_normalizer, to: new_version.normalizer)
        end

        segment = old_provenance[:segment].to_s
        if !segment.empty? && new_version.segment_revoked?(segment)
          status = :unavailable
          reasons << reason(:segment_revoked,
            "候选属于分区 #{segment}，该分区在新目录 #{new_version.version} 中已撤销或移除",
            segment: segment, directory: new_version.directory, version: new_version.version)
        end

        new_entry = new_version.entry(candidate.id)
        if new_entry.nil?
            unless status == :unavailable
              status = :unavailable
            end
          coordinate_match = new_version.entry_for_coordinates(candidate.coordinates) if candidate.coordinates
          if coordinate_match
            reasons << reason(:identity_rebased,
              "候选 id #{candidate.id} 在新目录中消失，但同一物理坐标仍由 #{coordinate_match['id']} 提供",
              candidate_id: candidate.id, replacement_id: coordinate_match['id'])
          else
            reasons << reason(:removed_from_catalog,
              "候选 #{candidate.id}（#{candidate.label || candidate.id}）在新目录 #{new_version.version} 的条目表中不存在",
              candidate_id: candidate.id)
          end
        else
          new_coordinates = coordinates_of(new_entry)
          if candidate.coordinates && new_coordinates && Array(candidate.coordinates).map(&:to_s) != new_coordinates.map(&:to_s)
            status = :relocated
            reasons << reason(:relocated,
              "候选 #{candidate.id} 仍存在，但物理位置由 #{candidate.coordinates.inspect} 变为 #{new_coordinates.inspect}",
              candidate_id: candidate.id, from: candidate.coordinates, to: new_coordinates)
          end
          old_segment = candidate.data['segment'] || candidate.data['region'] || candidate.data['area']
          if old_segment && new_entry['segment'] && old_segment.to_s != new_entry['segment'].to_s
            reasons << reason(:segment_changed,
              "候选 #{candidate.id} 所属分区由 #{old_segment} 改为 #{new_entry['segment']}",
              from_segment: old_segment, to_segment: new_entry['segment'])
          end
        end

        if reasons.empty?
          reasons << reason(:still_available,
            "候选 #{candidate.id} 在新目录 #{new_version.version} 中仍可用且约束一致")
        end
        build(candidate, status, reasons)
      end

      private

      def build(candidate, status, reasons)
        {
          candidate_id: candidate.id,
          label: candidate.label,
          coordinates: candidate.coordinates,
          status: status,
          reasons: reasons
        }
      end

      def reason(code, message, details = {})
        { code: code, message: message }.merge(details)
      end

      def coordinates_of(entry)
        return Array(entry['coordinates']) if entry['coordinates']
        return [entry['latitude'], entry['longitude']] if entry['latitude'] || entry['lat']
        nil
      end
    end

    ##
    # Thread-safe in-process cache of resolved candidate lists plus a scope
    # index supporting targeted revocation.
    #
    class ResultStore
      def initialize
        @mutex = Mutex.new
        @entries = {}
        @index = Hash.new { |hash, key| hash[key] = Set.new }
      end

      def fetch(key, binding, object, complete:, &loader)
        cached = nil
        @mutex.synchronize { cached = @entries[key] }
        if cached
          cached.mark_cached!
          return cached
        end
        results = loader.call
        entry = Entry.new(key: key, binding: binding, object: object, results: results, complete: complete)
        @mutex.synchronize do
          existing = @entries[key]
          if existing
            existing.mark_cached!
            return existing
          end
          @entries[key] = entry
          @index[binding.scope_index] << key
        end
        entry
      end

      def revoke
        removed = []
        @mutex.synchronize do
          @entries.each do |key, entry|
            if yield(entry)
              @entries.delete(key)
              removed << key
            end
          end
          @index.each_value { |keys| keys.subtract(removed) }
        end
        removed
      end

      def keys
        @mutex.synchronize { @entries.keys.dup }
      end

      def size
        @mutex.synchronize { @entries.size }
      end
    end

    ##
    # A cached resolution: the lookup results, the binding that produced them
    # and the per-candidate verifiable views.
    #
    class Entry
      attr_reader :key, :binding, :object, :results, :candidates, :complete, :fetched_at

      def initialize(key:, binding:, object:, results:, complete:)
        @key = key
        @binding = binding
        @object = object
        @results = results
        @complete = complete
        @candidates = results.each_with_index.map do |result, index|
          Candidate.from_result(result, binding, object, index)
        end
        @fetched_at = Time.now
        @cached = false
      end

      def cached?
        @cached
      end

      def mark_cached!
        @cached = true
      end
    end
  end

  def self.catalog(declaration = {}, &block)
    Catalog.bind(declaration, &block)
  end
end
