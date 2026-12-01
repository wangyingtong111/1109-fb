# frozen_string_literal: true

require 'active_support/core_ext/enumerable'
require 'active_support/core_ext/object/deep_dup'

module ActiveInteraction
  # A row value that already carries the interpretation selected by a parent
  # action. Passing one into another candidate set preserves the selected role
  # so the child action re-validates the same rule instead of re-guessing.
  class CandidateTagged
    # @return [Object] The already processed value.
    attr_reader :value

    # @return [Symbol] The selected candidate role.
    attr_reader :role

    # @return [Symbol] How the role was selected.
    attr_reader :source

    # @return [Hash, nil] Trace information (original index, business path).
    attr_reader :origin

    def initialize(value, role, source: :explicit, origin: nil)
      raise ArgumentError, 'a tagged candidate value requires a role' if role.nil?

      @value = value
      @role = role.to_sym
      @source = source
      @origin = origin
    end

    # @return [Boolean]
    def tagged?
      true
    end

    # The marker used by {CandidateSet} to select this row's rule.
    #
    # @return [Symbol]
    def marker
      role
    end

    # @return [Hash]
    def to_h
      { value: value, role: role, source: source, origin: origin }
    end
  end

  # An Array of committed candidate values that keeps the batch review attached
  # so the framework's second (validation) pass reproduces the same decisions
  # and error positions. It behaves like a plain Array for business code.
  class CandidateArray < Array
    # @return [BatchReview, nil]
    attr_accessor :dispatch_review

    def initialize(values = [], review = nil)
      super(values)
      @dispatch_review = review
    end

    # Keep the subclass (and its review) visible through filter casting.
    def to_a
      self
    end

    # @return [BatchReview, nil]
    def review
      dispatch_review
    end
  end

  # Per-row child input for a candidate array. It wraps the {CandidateDecision}
  # so the standard {ArrayInput} child machinery and tooling keep working.
  class CandidateRowInput < Input
    # @return [CandidateDecision]
    attr_reader :decision

    # @param filter [Filter] The owning array filter.
    # @param decision [CandidateDecision]
    def initialize(filter, decision)
      super(filter, value: decision.value)
      @decision = decision
    end
  end

  # One selectable interpretation rule in a {CandidateSet}. A candidate wraps
  # an ordinary {Filter} (built from the same DSL as array element filters or
  # supplied as an existing filter instance).
  class Candidate
    include Missable

    # @return [Symbol] Stable role name used by business markers and reports.
    attr_reader :role

    # @return [Array<Symbol>] Marker aliases (role plus declared tags).
    attr_reader :tags

    # @return [Filter, nil] The rule filter once defined.
    attr_reader :rule_filter

    # @param role [Symbol, String] Stable role/rule name.
    # @param filter [Filter, nil] An existing filter; when omitted a block is
    #   evaluated with the normal filter DSL.
    # @param tags [Array<Symbol, String>] Additional business marker aliases.
    def initialize(role, filter: nil, tags: [], &block)
      @role = role.to_sym
      @tags = [@role, *Array(tags).map(&:to_sym)].uniq
      @filter = filter
      @block = block
    end

    # Builds the filter from the DSL block, if needed.
    #
    # @return [Filter]
    def define!
      return @filter if @filter

      raise InvalidFilterError, "candidate #{role} requires a filter" unless @block

      instance_eval(&@block)
      raise InvalidFilterError, "candidate #{role} requires exactly one filter" unless @filter

      @filter
    end

    # The filter slug (e.g. `:integer`), used as the rule identity in reports.
    #
    # @return [Symbol]
    def rule_name
      @filter ? @filter.class.slug : role
    end

    # @param marker [Symbol, String, nil]
    #
    # @return [Boolean]
    def marker?(marker)
      return false if marker.nil?

      key = marker.to_sym
      @tags.include?(key) || @tags.map(&:to_s).include?(marker.to_s)
    end

    # Tries this rule against a value without touching the outer interaction.
    #
    # @param value [Object]
    # @param context [Base, nil]
    #
    # @return [CandidateTrial]
    def trial(value, context)
      define!
      CandidateTrial.new(self, @filter.process(preview_copy(value), context))
    end

    # Coerces a programmer-provided rule into a {Candidate}.
    #
    # @param rule [Candidate, Filter, Array]
    #
    # @return [Candidate]
    def self.coerce(rule)
      case rule
      when Candidate
        rule
      when Filter
        Candidate.new(rule.class.slug, filter: rule)
      when Array
        raise InvalidFilterError, 'candidate array rules need a role and a filter' unless rule.size == 2

        Candidate.new(rule.first, filter: rule.last)
      else
        raise InvalidFilterError, "invalid candidate rule: #{rule.inspect}"
      end
    end

    private

    # Candidate trials are previews. Mutable row payloads are copied so a
    # rejected custom filter cannot change the value another rule sees or the
    # interaction's already validated input.
    def preview_copy(value)
      case value
      when String, Array, Hash
        value.deep_dup
      else
        value
      end
    end

    def method_missing(slug, *args, &block)
      super(slug, *args) do |klass, names, options|
        raise InvalidFilterError, "candidate #{role} filters cannot name attributes" if names.any?
        raise InvalidFilterError, "candidate #{role} already defines a filter" if @filter

        @filter = klass.new(:'', options, &block)
      end
    end

    def respond_to_missing?(slug, *)
      Filter.factory(slug) ? true : super
    rescue MissingFilterError
      false
    end
  end

  # The result of trying one {Candidate} against one row value.
  class CandidateTrial
    # @return [Candidate]
    attr_reader :candidate

    # @return [Input]
    attr_reader :input

    def initialize(candidate, input)
      @candidate = candidate
      @input = input
    end

    # @return [Symbol]
    def role
      candidate.role
    end

    # @return [Boolean]
    def accepted?
      input.errors.none?
    end

    # @return [Object] The converted value when accepted.
    def value
      input.value
    end

    # @return [Filter::Error, nil]
    def error
      input.errors.first
    end

    # @return [Symbol, nil]
    def error_type
      error&.type
    end

    # @return [Hash]
    def to_h
      {
        role: role,
        rule: candidate.rule_name,
        accepted: accepted?,
        value: value,
        error: error_type
      }
    end
  end

  # The resolution outcome for a single array row.
  class CandidateDecision
    # @return [Integer] Original zero-based row index.
    attr_reader :index

    # @return [Object] The original row value (including any marker wrapper).
    attr_reader :raw

    # @return [Object] The payload handed to the candidate rule.
    attr_reader :payload

    # @return [Symbol, String, nil] The business marker supplied for the row.
    attr_reader :marker

    # @return [Symbol] How resolution happened: `:explicit`, `:group_default` or
    #   `:shape`.
    attr_reader :source

    # @return [Symbol] `:selected`, `:ambiguous`, `:invalid` or `:conflict`.
    attr_reader :status

    # @return [Candidate, nil] The selected or attempted rule.
    attr_reader :candidate

    # @return [CandidateTrial, nil] The winning/attempted trial.
    attr_reader :trial

    # @return [Array<CandidateTrial>] Every trial performed for the row.
    attr_reader :trials

    # @return [Filter::Error, nil] The rule error for an explicit/default miss.
    attr_reader :source_error

    # @return [Symbol, nil] Aggregate error type for ambiguous/conflict rows.
    attr_reader :issue_type

    # @return [Hash] Aggregate error options.
    attr_reader :issue_options

    # @return [String, nil] Business path (e.g. `groups[0].lines[1]`).
    attr_reader :path

    def initialize(index:, raw:, payload:, status:, source:,
                   marker: nil, candidate: nil, trial: nil, trials: [],
                   source_error: nil, issue_type: nil, issue_options: {}, path: nil)
      @index = index
      @raw = raw
      @payload = payload
      @status = status
      @source = source
      @marker = marker
      @candidate = candidate
      @trial = trial
      @trials = trials
      @source_error = source_error
      @issue_type = issue_type
      @issue_options = issue_options
      @path = path
    end

    def selected?
      status == :selected
    end

    def ambiguous?
      status == :ambiguous
    end

    def invalid?
      status == :invalid
    end

    def conflict?
      status == :conflict
    end

    # A row is confirmable when exactly one rule committed a valid value.
    #
    # @return [Boolean]
    def confirmable?
      selected?
    end

    # The committed business value: the converted value for a selected row,
    # otherwise the extracted payload (the original row is retained on `raw`).
    #
    # @return [Object]
    def committed_value
      selected? ? trial.value : payload
    end

    # The processed value of the winning rule for a selected row; otherwise
    # the payload that was offered to the rules.
    #
    # @return [Object]
    def value
      selected? ? trial.value : payload
    end

    # The selected/attempted rule role.
    #
    # @return [Symbol, nil]
    def role
      candidate&.role
    end

    # The selected/attempted rule identity (filter slug).
    #
    # @return [Symbol, nil]
    def rule_name
      candidate&.rule_name
    end

    # Roles of every candidate that accepted the row.
    #
    # @return [Array<Symbol>]
    def candidate_roles
      trials.map(&:role)
    end

    # A role-carrying value suitable for a child action. Returns nil for a row
    # that did not resolve to exactly one role, so preview-only trials can
    # never be mistaken for a committed interpretation.
    #
    # @return [CandidateTagged, nil]
    def tagged
      return nil unless selected?

      CandidateTagged.new(
        committed_value,
        role,
        source: source || :explicit,
        origin: { index: index, path: path }.compact
      )
    end

    # @return [Hash] Batch-review entry.
    def to_h
      {
        index: index,
        path: path,
        raw: raw,
        value: selected? ? trial.value : payload,
        status: status,
        role: role,
        rule: rule_name,
        marker: marker,
        source: source,
        confirmable: confirmable?,
        candidate_roles: candidate_roles,
        trials: trials.map(&:to_h)
      }
    end
  end

  # The full result of reviewing an array of rows against a {CandidateSet}.
  class BatchReview
    # @return [CandidateSet]
    attr_reader :set

    # @return [Array<CandidateDecision>]
    attr_reader :decisions

    def initialize(set, decisions)
      @set = set
      @decisions = decisions
    end

    # Committed values in original order (selected rows are converted).
    #
    # @return [Array]
    def values
      decisions.map(&:committed_value)
    end

    # @return [Array<Hash>] One review entry per row.
    def items
      decisions.map(&:to_h)
    end

    # Indexes of rows that resolved to exactly one valid rule.
    #
    # @return [Array<Integer>]
    def confirmable_indexes
      decisions.each_index.select { |index| decisions[index].confirmable? }
    end

    # Contiguous runs of confirmable rows (adjacent items that stay valid).
    #
    # @return [Array<Hash>]
    def confirmable_runs
      runs = []
      current = nil

      confirmable_indexes.each do |index|
        if current && index == current[:end] + 1
          current[:end] = index
          current[:indexes] << index
        else
          current = { start: index, end: index, indexes: [index] }
          runs << current
        end
      end

      runs
    end

    # Statuses of the neighboring rows around an index.
    #
    # @param index [Integer]
    #
    # @return [Hash]
    def adjacent_status(index)
      {
        previous: index.positive? ? decisions[index - 1]&.status : nil,
        next: decisions[index + 1]&.status
      }
    end

    # @return [Hash] Human/JSON-readable batch review.
    def as_json(*)
      {
        rules: set.role_names,
        default_role: set.default_role,
        items: items,
        confirmable_indexes: confirmable_indexes,
        confirmable_runs: confirmable_runs,
        adjacent: decisions.each_with_index.map do |_, index|
          adjacent_status(index)
        end
      }
    end

    alias to_h as_json
  end

  # Dispatches each array row to an ordered set of candidate filters.
  #
  # Resolution order for a row:
  # 1. An explicit business marker (`CandidateTagged`, a marker key in a row
  #    hash, or the `marker:` argument) selects that exact rule. A failed
  #    explicit rule is reported against itself; other rules are never tried
  #    as a fallback.
  # 2. Otherwise the group's `default_role` (scoped to this candidate set) is
  #    used; a row marker always wins over it.
  # 3. Otherwise every candidate is trialed in definition order. Exactly one
  #    acceptance auto-selects it; multiple acceptances are ambiguous; none
  #    is invalid.
  class CandidateSet
    # @return [Array<Candidate>]
    attr_reader :candidates

    # @return [Symbol, nil] Group-scoped default role.
    attr_reader :default_role

    # @return [Array<Symbol>] Hash keys used to read a row marker.
    attr_reader :marker_keys

    # @return [Symbol, nil] Hash key holding the payload in a marked row.
    attr_reader :value_key

    # @param candidates [Array<Candidate, Filter, Array>] Ordered rules.
    # @param default_role [Symbol, String, nil] Group-only default role.
    # @param marker_keys [Array<Symbol, String>, Symbol, String, nil]
    # @param value_key [Symbol, String, nil]
    def initialize(candidates = [], default_role: nil, marker_keys: nil, value_key: nil)
      @candidates = Array(candidates).map { |rule| Candidate.coerce(rule) }
      if @candidates.map(&:role).uniq.size != @candidates.size
        raise InvalidFilterError, 'candidate roles must be unique'
      end

      @by_role = @candidates.index_by(&:role)
      @default_role = default_role&.to_sym
      @marker_keys = normalize_keys(marker_keys, %i[role marker kind type])
      @value_key = value_key&.to_sym

      raise InvalidFilterError, 'a candidate set requires at least one rule' if @candidates.empty?

      if @default_role && !find(@default_role)
        raise InvalidFilterError, "unknown candidate default role: #{@default_role.inspect}"
      end
    end

    # @return [Array<Symbol>]
    def role_names
      candidates.map(&:role)
    end

    # Reviews every row, preserving candidate definition order and row indexes.
    #
    # @param items [Array]
    # @param context [Base, nil]
    # @param default_role [Symbol, String, nil] Per-call override.
    #
    # @return [BatchReview]
    def review(items, context: nil, default_role: nil)
      decisions = Array(items).each_with_index.map do |raw, index|
        resolve(raw, index: index, context: context, default_role: default_role)
      end
      BatchReview.new(self, decisions)
    end

    # Resolves a single row.
    #
    # @param raw [Object]
    # @param index [Integer]
    # @param context [Base, nil]
    # @param marker [Symbol, String, nil] Explicit marker for this row.
    # @param default_role [Symbol, String, nil] Per-call group default.
    # @param path [String, nil] Business path for traceability.
    #
    # @return [CandidateDecision]
    def resolve(raw, index: 0, context: nil, marker: nil, default_role: nil, path: nil)
      payload, row_marker, = split_row(raw)
      marker ||= row_marker
      effective_default = default_role || @default_role

      if marker
        resolve_explicit(raw, payload, marker, index, context, path)
      elsif effective_default && (candidate = find(effective_default))
        resolve_candidate(candidate, raw, payload, index, context, :group_default, path)
      else
        resolve_shape(raw, payload, index, context, path)
      end
    end

    # Finds a candidate by role or marker alias.
    #
    # @param marker [Symbol, String]
    #
    # @return [Candidate, nil]
    def find(marker)
      return nil if marker.nil?
      return nil unless marker.respond_to?(:to_sym)

      key = marker.to_sym
      @by_role[key] || candidates.find { |candidate| candidate.marker?(marker) }
    end

    private

    def normalize_keys(keys, defaults)
      return defaults if keys.nil?

      Array(keys).map(&:to_sym)
    end

    def split_row(raw)
      if raw.is_a?(CandidateTagged)
        [raw.value, raw.role, raw.source]
      elsif raw.is_a?(Hash)
        split_hash_row(raw)
      else
        [raw, nil, nil]
      end
    end

    def split_hash_row(hash)
      key = marker_keys.find do |candidate_key|
        hash.key?(candidate_key) || hash.key?(candidate_key.to_s)
      end

      return [extract_payload(hash), nil, nil] unless key

      marker = hash[key] || hash[key.to_s]
      [extract_payload(hash), marker, :explicit]
    end

    def extract_payload(hash)
      if @value_key
        hash[@value_key] || hash[@value_key.to_s]
      elsif hash.key?(:value) || hash.key?('value')
        hash[:value] || hash['value']
      else
        hash
      end
    end

    def resolve_explicit(raw, payload, marker, index, context, path)
      candidate = find(marker)
      unless candidate
        return CandidateDecision.new(
          index: index, raw: raw, payload: payload, status: :conflict, source: :explicit,
          marker: marker, path: path, issue_type: :candidate_role_conflict,
          issue_options: conflict_options(marker)
        )
      end

      resolve_candidate(candidate, raw, payload, index, context, :explicit, path, marker: marker)
    end

    def resolve_candidate(candidate, raw, payload, index, context, source, path, marker: nil)
      trial = candidate.trial(payload, context)
      if trial.accepted?
        CandidateDecision.new(
          index: index, raw: raw, payload: payload, status: :selected, source: source,
          marker: marker || candidate.role, candidate: candidate, trial: trial,
          trials: [trial], path: path
        )
      else
        CandidateDecision.new(
          index: index, raw: raw, payload: payload, status: :invalid, source: source,
          marker: marker || candidate.role, candidate: candidate, trial: trial,
          trials: [trial], source_error: trial.error, path: path
        )
      end
    end

    def resolve_shape(raw, payload, index, context, path)
      trials = candidates.map { |candidate| candidate.trial(payload, context) }
      accepted = trials.select(&:accepted?)

      shape_decision(raw, payload, index, path, trials, accepted)
    end

    def shape_decision(raw, payload, index, path, trials, accepted)
      case accepted.size
      when 1
        trial = accepted.first
        CandidateDecision.new(
          index: index, raw: raw, payload: payload, status: :selected, source: :shape,
          candidate: trial.candidate, trial: trial, trials: trials, path: path
        )
      when 0
        if trials.size == 1
          trial = trials.first
          CandidateDecision.new(
            index: index, raw: raw, payload: payload, status: :invalid, source: :shape,
            candidate: trial.candidate, trial: trial, trials: trials,
            source_error: trial.error, path: path
          )
        else
          CandidateDecision.new(
            index: index, raw: raw, payload: payload, status: :invalid, source: :shape,
            trials: trials, path: path, issue_type: :invalid_candidates,
            issue_options: { rules: role_labels, candidate_roles: role_names }
          )
        end
      else
        CandidateDecision.new(
          index: index, raw: raw, payload: payload, status: :ambiguous, source: :shape,
          trials: trials, path: path, issue_type: :ambiguous_candidates,
          issue_options: { roles: role_labels, candidate_roles: accepted.map(&:role) }
        )
      end
    end

    def conflict_options(marker)
      { role: marker, roles: role_labels, candidate_roles: role_names }
    end

    def role_labels
      role_names.join(', ')
    end
  end
end
