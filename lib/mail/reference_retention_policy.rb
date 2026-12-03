# encoding: utf-8
# frozen_string_literal: true

module Mail
  # The result of resolving the References and In-Reply-To headers for a
  # bounded reply thread.
  class ReferenceResolution
    attr_reader :references, :in_reply_to, :root, :discarded, :unresolved,
                :limit, :strategy, :candidates

    def initialize(references, in_reply_to, root, discarded, unresolved, limit, strategy, candidates = [])
      @references = references.dup
      @in_reply_to = in_reply_to
      @root = root
      @discarded = discarded.dup
      @unresolved = unresolved.dup
      @limit = limit
      @strategy = strategy
      @candidates = candidates.dup
    end

    def references_header
      return nil if references.empty?

      references.map { |id| "<#{id}>" }.join(' ')
    end

    def in_reply_to_header
      "<#{in_reply_to}>" if in_reply_to
    end

    def dropped
      discarded
    end

    def kept
      references
    end

    def retained
      references
    end

    def unknown
      unresolved
    end

    def unresolved_references
      unresolved
    end

    def unresolved_roots
      unresolved
    end

    def unresolved_candidates
      unresolved
    end

    def [](key)
      to_h[key.to_sym]
    end

    def to_h
      {
        references: references,
        in_reply_to: in_reply_to,
        root: root,
        discarded: discarded,
        unresolved: unresolved,
        limit: limit,
        strategy: strategy,
        candidates: candidates
      }
    end
  end

  # A configurable, bounded retention policy for reply References headers.
  #
  # The default policy keeps the oldest retained reference (normally the
  # thread root) and the direct parent. When a limit is reached, references
  # between those two are dropped from the front of the retained tail.
  #
  # Message#reply accepts the policy as a Hash:
  #
  #   original.reply(:reference_limit => 3)
  #
  # It can also be supplied as an already built policy:
  #
  #   policy = Mail::ReferenceRetentionPolicy.new(:limit => 3)
  #   original.reply(:reference_policy => policy)
  #
  # Candidate roots are optional. They are only placed into the thread when
  # their source information establishes a connection. Other candidates are
  # reported through the reply's ReferenceResolution object.
  class ReferenceRetentionPolicy
    LIMIT_KEYS = [
      :limit, :capacity, :max, :maximum, :size,
      :reference_limit, :references_limit,
      :reference_capacity, :references_capacity,
      :reference_budget, :references_budget, :budget,
      :max_references, :maximum_references, :max_reference_count
    ].freeze

    ROOT_KEYS = [
      :root, :thread_root, :reference_root, :references_root,
      :root_message_id, :thread_root_id, :thread_root_message_id,
      :business_root, :business_thread_root
    ].freeze

    THREAD_KEYS = [
      :thread, :business_thread, :thread_chain, :current_thread,
      :thread_ids, :business_thread_ids, :business_chain, :business_thread_chain
    ].freeze

    CANDIDATE_KEYS = [
      :roots, :candidate_roots, :reference_roots, :references_roots,
      :candidate_root, :candidates, :source_roots,
      :thread_roots, :known_roots, :known_candidate_roots,
      :reference_candidates, :thread_candidates,
      :sources, :source_info, :reference_sources, :reference_source_info,
      :reference_source_candidates,
      :source, :lineages, :branches
    ].freeze

    STRATEGY_KEYS = [
      :keep, :retention, :retention_strategy,
      :reference_strategy, :references_strategy, :strategy, :mode
    ].freeze

    NESTED_POLICY_KEYS = [
      :policy, :reference_policy, :references_policy,
      :reference_retention, :references_retention,
      :thread_policy, :references_retention_policy
    ].freeze

    OPTION_KEYS = (
      LIMIT_KEYS + ROOT_KEYS + THREAD_KEYS + CANDIDATE_KEYS +
      STRATEGY_KEYS + NESTED_POLICY_KEYS
    ).uniq.freeze

    CHAIN_KEYS = [
      :chain, :path, :references, :ancestors, :history,
      :message_ids, :ids, :messages, :parents, :thread_path,
      :descendants, :lineage, :sequence, :thread, :thread_ids
    ].freeze

    CANDIDATE_ID_KEYS = [
      :id, :message_id, :root, :thread_root, :root_id,
      :reference_id, :references_id, :head, :start, :thread_head
    ].freeze

    PARENT_KEYS = [
      :parent, :parent_id, :direct_parent, :in_reply_to,
      :parent_message_id, :reply_to_message_id,
      :tail, :end, :current_parent_id
    ].freeze

    CERTAIN_KEYS = [
      :certain, :verified, :connected, :confirmed, :proven,
      :known, :linked, :connected_to_parent, :verified_connection,
      :definitive, :trusted, :has_connection, :connection_known
    ].freeze

    VALID_MESSAGE_ID = /\A[^\s<>]+@[^\s<>]+\z/.freeze

    attr_reader :limit, :strategy, :thread_root

    # Remove policy options from a reply argument hash without mutating the
    # caller's hash. Returns [policy_options, remaining_options].
    def self.extract_options(hash)
      policy_options = {}
      remaining_options = {}

      hash.each_pair do |key, value|
        option_key = normalize_option_key(key)
        if OPTION_KEYS.include?(option_key)
          policy_options[option_key] = value
        elsif option_key == :references && policy_value?(value)
          policy_options[:references_policy] = value
        else
          remaining_options[key] = value
        end
      end

      [policy_options, remaining_options]
    end

    def self.policy_value?(value)
      return true if value.is_a?(ReferenceRetentionPolicy) || value.is_a?(Numeric)
      return !extract_options(value).first.empty? if value.is_a?(Hash)

      !value.is_a?(String) && !value.is_a?(Symbol) &&
        (value.respond_to?(:limit) || value.respond_to?(:to_h))
    end

    def self.normalize_option_key(key)
      key.to_s.tr('-', '_').gsub(/([A-Z])/, '_\1').downcase.sub(/\A_/, '').to_sym
    end

    def initialize(value = nil, options = {})
      @raw_options = {}
      merge_policy_value(value)
      merge_policy_value(options)
      flatten_nested_options!

      @limit = normalize_limit(extract_first_option(LIMIT_KEYS))
      @strategy = normalize_strategy(extract_first_option(STRATEGY_KEYS))
      @thread_root = normalize_id(extract_first_option(ROOT_KEYS))
      @thread_chain = normalize_thread(extract_first_option(THREAD_KEYS))
      @candidates = normalize_candidates
    end

    # Resolve a message (or a Hash with :references, :in_reply_to and
    # :message_id keys) against this policy. The source object is never
    # modified.
    def resolve(source)
      context = context_for(source)
      parent_id = normalize_id(context[:message_id])

      if parent_id.nil?
        return ReferenceResolution.new([], nil, nil, [], [], limit, strategy, candidate_ids)
      end

      references = normalize_ids(context[:references])
      in_reply_to = normalize_ids(context[:in_reply_to])
      references = [in_reply_to.first] if references.empty? && in_reply_to.length == 1

      references = ensure_parent_at_end(references, parent_id)
      preferred = preferred_thread(references, parent_id)

      if preferred
        references = integrate_preferred_chain(references, preferred[:chain], parent_id)
      elsif thread_root
        references = promote_root(references, thread_root, parent_id)
      end

      references = ensure_parent_at_end(references, parent_id)
      unresolved = unresolved_candidates(references, parent_id, preferred)
      retained, discarded = trim(references, parent_id)

      ReferenceResolution.new(
        retained,
        parent_id,
        retained.first,
        discarded,
        unresolved,
        limit,
        strategy,
        candidate_ids
      )
    end
    alias apply resolve

    def candidate_roots
      candidate_ids
    end

    def to_h
      @raw_options.dup
    end

    def inspect
      "#<#{self.class.name} limit=#{limit.inspect} strategy=#{strategy.inspect} root=#{thread_root.inspect} candidates=#{candidate_ids.inspect}>"
    end

    private

      def merge_policy_value(value)
        return if value.nil?

        case value
        when ReferenceRetentionPolicy
          @raw_options.merge!(value.to_h)
        when Numeric
          @raw_options[:limit] = value unless @raw_options.key?(:limit)
        when Hash
          value.each_pair do |key, item|
            @raw_options[self.class.normalize_option_key(key)] = item
          end
        when String, Symbol
          text = value.to_s
          if text =~ /\A\d+\z/
            @raw_options[:limit] = text.to_i unless @raw_options.key?(:limit)
          else
            @raw_options[:strategy] = value unless @raw_options.key?(:strategy)
          end
        else
          if value.respond_to?(:to_h)
            merge_policy_value(value.to_h)
          elsif value.respond_to?(:limit)
            @raw_options[:limit] = value.limit unless @raw_options.key?(:limit)
          end
        end
      end

      def flatten_nested_options!
        nested = {}
        NESTED_POLICY_KEYS.each do |key|
          next unless @raw_options.key?(key)

          value = @raw_options.delete(key)
          nested_options = options_from_policy_value(value)
          nested_options.each_pair do |nested_key, nested_value|
            nested[nested_key] = nested_value unless nested.key?(nested_key)
          end
        end

        @raw_options = nested.merge(@raw_options)
      end

      def options_from_policy_value(value)
        case value
        when nil
          {}
        when ReferenceRetentionPolicy
          value.to_h
        when Hash
          options = {}
          value.each_pair do |key, item|
            options[self.class.normalize_option_key(key)] = item
          end
          options
        when Numeric
          { :limit => value }
        when String, Symbol
          text = value.to_s
          text =~ /\A\d+\z/ ? { :limit => text.to_i } : { :strategy => value }
        else
          options = {}
          if value.respond_to?(:to_h)
            value.to_h.each_pair do |key, item|
              options[self.class.normalize_option_key(key)] = item
            end
            options
          elsif value.respond_to?(:limit)
            { :limit => value.limit }
          else
            {}
          end
        end
      end

      def extract_first_option(keys)
        keys.each do |key|
          return @raw_options[key] if @raw_options.key?(key) && !@raw_options[key].nil?
        end
        nil
      end

      def normalize_limit(value)
        return nil if value.nil? || value == false

        integer = case value
                  when Numeric
                    value.to_i
                  when String
                    Integer(value, 10) rescue nil
                  else
                    value.to_i if value.respond_to?(:to_i)
                  end
        return nil if integer.nil?

        integer < 0 ? 0 : integer
      end

      def normalize_strategy(value)
        case value.to_s.tr('-', '_').downcase
        when '', 'first_and_last', 'head_and_tail', 'keep_first_and_last',
             'root_and_parent', 'root_and_tail'
          :head_and_tail
        when 'tail', 'last', 'recent', 'recent_only', 'parent_and_recent'
          :tail
        when 'head', 'first', 'root_only', 'first_only'
          :head
        else
          :head_and_tail
        end
      end

      def normalize_thread(value)
        return nil if value.nil?

        candidate = candidate_from(value, true)
        return nil unless candidate

        candidate[:certain] = true
        candidate
      end

      def normalize_candidates
        candidates = []
        CANDIDATE_KEYS.each do |key|
          next unless @raw_options.key?(key)

          value = @raw_options[key]
          values = value.is_a?(Array) ? value : [value]
          values.each do |item|
            candidate = candidate_from(item, false)
            candidates << candidate if candidate
          end
        end

        candidates
      end

      def candidate_from(value, as_chain)
        case value
        when nil
          nil
        when Hash
          candidate_from_hash(value, as_chain)
        when Array
          ids = normalize_ids(value)
          return nil if ids.empty?

          {
            :id => ids.first,
            :chain => ids,
            :parent => nil,
            :certain => as_chain,
            :source => value
          }
        when String, Symbol
          ids = normalize_ids(value.to_s)
          return nil if ids.empty?

          {
            :id => ids.first,
            :chain => ids,
            :parent => nil,
            :certain => as_chain,
            :source => value
          }
        else
          if value.respond_to?(:to_h)
            candidate_from_hash(value.to_h, as_chain)
          elsif value.respond_to?(:message_id)
            candidate_from_hash({ :id => value.message_id }, as_chain)
          end
        end
      end

      def candidate_from_hash(hash, as_chain)
        options = {}
        hash.each_pair do |key, value|
          options[self.class.normalize_option_key(key)] = value
        end

        id = normalize_id(extract_hash_option(options, CANDIDATE_ID_KEYS))
        chain = normalize_hash_ids(options, CHAIN_KEYS)
        parent = normalize_id(extract_hash_option(options, PARENT_KEYS))
        certain = certain_candidate?(options) || as_chain

        chain = [id] if chain.empty? && id
        chain.unshift(id) if id && chain.first != id
        chain << parent if parent && !chain.include?(parent)
        id ||= chain.first
        return nil unless id

        {
          :id => id,
          :chain => chain,
          :parent => parent,
          :certain => certain,
          :source => hash
        }
      end

      def extract_hash_option(options, keys)
        keys.each do |key|
          return options[key] if options.key?(key) && !options[key].nil?
        end
        nil
      end

      def normalize_hash_ids(options, keys)
        keys.each do |key|
          next unless options.key?(key)

          ids = normalize_ids(options[key])
          return ids unless ids.empty?
        end
        []
      end

      def certain_candidate?(options)
        key = CERTAIN_KEYS.find { |item| options.key?(item) }
        return false unless key

        value = options[key]
        value == true || value.to_s =~ /\A(1|true|yes|verified|confirmed|connected|known)\z/i
      end

      def context_for(source)
        if source.is_a?(Hash)
          options = {}
          source.each_pair do |key, value|
            options[self.class.normalize_option_key(key)] = value
          end
          {
            :references => extract_hash_option(options, [:references, :reference]),
            :in_reply_to => extract_hash_option(options, [:in_reply_to, :inreplyto, :reply_to]),
            :message_id => extract_hash_option(options, [:message_id, :messageid, :id])
          }
        elsif source.respond_to?(:message_id)
          {
            :references => field_value(source, :references),
            :in_reply_to => field_value(source, :in_reply_to),
            :message_id => source.message_id
          }
        else
          { :references => source, :in_reply_to => nil, :message_id => nil }
        end
      end

      def field_value(source, name)
        field = source[name] if source.respond_to?(:[])
        field = source.send(name) if field.nil? && source.respond_to?(name)
        field.respond_to?(:value) ? field.value : field
      end

      def normalize_id(value)
        if value.respond_to?(:message_id) && !value.is_a?(String)
          value = value.message_id
        elsif !value.is_a?(String) && value.respond_to?(:message_ids)
          value = value.message_ids.first
        end

        id = value.to_s.strip
        while id.start_with?('<') && id.end_with?('>') && id.length > 1
          id = id[1...-1].strip
        end
        id =~ VALID_MESSAGE_ID ? id : nil
      end

      def normalize_ids(value)
        ids = case value
              when nil
                []
              when Array
                value.each_with_object([]) do |item, result|
                  result.concat(normalize_ids(item))
                end
              else
                if !value.is_a?(String) && value.respond_to?(:message_ids)
                  normalize_ids(value.message_ids)
                else
                  parse_message_ids(value.to_s)
                end
              end

        ids.each_with_object([]) do |id, result|
          result << id unless result.include?(id)
        end
      end

      def parse_message_ids(value)
        text = value.to_s.dup
        text = text.gsub(/\r\n[ \t]+/, ' ')
        text = text.gsub(/[\r\n]+/, ' ')

        if text.include?('<') || text.include?('>')
          bracketed = []
          text.scan(/<([^<>]*)>/) do |match|
            id = normalize_id(match.first)
            bracketed << id if id
          end
          bracketed
        else
          text.split(/[\s,;]+/).each_with_object([]) do |token, result|
            id = normalize_id(token)
            result << id if id
          end
        end
      end

      def ensure_parent_at_end(references, parent_id)
        ids = references.reject { |id| id == parent_id }
        ids << parent_id
        normalize_ids(ids)
      end

      def preferred_thread(references, parent_id)
        return @thread_chain if @thread_chain

        proven = @candidates.select do |candidate|
          candidate_proven?(candidate, references, parent_id)
        end

        if thread_root
          match = proven.find do |candidate|
            candidate[:id] == thread_root || candidate[:chain].first == thread_root
          end
          return match if match
          return {
            :id => thread_root,
            :chain => [thread_root],
            :parent => nil,
            :certain => true,
            :source => nil
          }
        end

        return proven.first if proven.length == 1
        return nil if proven.length > 1
        return @candidates.first if @candidates.length == 1

        nil
      end

      def candidate_proven?(candidate, references, parent_id)
        return true if candidate[:certain]
        return true if candidate[:parent] && candidate[:parent] == parent_id
        return true if candidate[:chain].include?(parent_id)

        !(candidate[:chain] & references).empty? && candidate[:chain].first == references.first
      end

      def integrate_preferred_chain(references, chain, parent_id)
        chain_ids = normalize_ids(chain).reject { |id| id == parent_id }
        existing = references.reject { |id| id == parent_id }
        return references if chain_ids.empty?

        head = chain_ids.first
        chain_tail = chain_ids[1..-1] || []
        extras = existing.reject { |id| chain_ids.include?(id) }
        ordered = [head] + extras + chain_tail
        ensure_parent_at_end(ordered, parent_id)
      end

      def promote_root(references, root, parent_id)
        root = normalize_id(root)
        return references unless root

        existing = references.reject { |id| id == parent_id || id == root }
        ensure_parent_at_end(existing.unshift(root), parent_id)
      end

      def unresolved_candidates(references, parent_id, preferred)
        selected_id = preferred && preferred[:id]
        @candidates.each_with_object([]) do |candidate, result|
          id = candidate[:id]
          next if id.nil? || id == parent_id
          next if references.include?(id) || id == selected_id
          next if candidate_proven?(candidate, references, parent_id)

          result << id unless result.include?(id)
        end
      end

      def trim(references, parent_id)
        ids = normalize_ids(references)
        return [ids, []] if limit.nil?
        return [[], ids] if limit.zero?
        return [ids, []] if ids.length <= limit

        retained = case strategy
                   when :tail
                     ids.last(limit)
                   when :head
                     head = ids.first(limit)
                     if head.include?(parent_id)
                       head
                     else
                       head[0...-1] + [parent_id]
                     end
                   else
                     head_count = limit > 1 ? 1 : 0
                     tail_count = limit - head_count
                     head = ids.first(head_count)
                     tail = ids.last(tail_count)
                     head + tail
                   end

        retained = ensure_parent_at_end(retained, parent_id) unless retained.empty?
        discarded = ids.reject { |id| id == parent_id || retained.include?(id) }
        [retained, discarded]
      end

      def candidate_ids
        @candidates.map { |candidate| candidate[:id] }.compact.uniq
      end
  end

  # Compatibility aliases for callers that prefer shorter names.
  ReferencesPolicy = ReferenceRetentionPolicy
  ReferencePolicy = ReferenceRetentionPolicy
end
