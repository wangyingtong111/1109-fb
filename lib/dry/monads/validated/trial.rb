# frozen_string_literal: true

module Dry
  module Monads
    class Validated
      # An identity-keyed summary of a batch of independent validation
      # actions.
      #
      # A regular {Validated#to_result} conversion only keeps the combined
      # error of a failed round: the values produced by the rows that
      # actually passed are lost, so callers have to run the same business
      # checks a second time to recover them. A Trial keeps every outcome in
      # its own slot, tagged with the input row identity, which makes the
      # reusable values available after a failed pre-check.
      #
      # Rows that depend on an unsatisfied requirement are recorded with a
      # {Skipped} marker: they never ran, so they are neither failures nor
      # successes and never end up in the error list.
      #
      # @example running a batch
      #   trial = Dry::Monads::Validated::Trial.run(
      #     A: -> { Valid(7) },
      #     B: -> { Invalid(["B"]) },
      #     C: -> { Invalid(["C"]) }
      #   )
      #   trial.summary # => { passed: { A: 7 }, failed: [:"B", :"C"] }
      #   trial.to_result # keeps the old "all or nothing" contract
      #
      class Trial
        include Dry::Equalizer(:entries)

        # One slot of a trial, bound to an input row identity.
        #
        # @api public
        class Entry
          include Dry::Equalizer(:id, :outcome)

          # @return [Object] input row identity
          attr_reader :id

          # @return [Validated::Valid, Validated::Invalid, Trial::Skipped]
          #   the structured outcome of the row, or a pending marker
          attr_reader :outcome

          # @param id [Object] input row identity
          # @param outcome [Validated::Valid, Validated::Invalid, Trial::Skipped]
          def initialize(id, outcome)
            @id = id
            @outcome = outcome
          end

          # @return [Boolean]
          def passed? = outcome.is_a?(Validated::Valid)

          # @return [Boolean]
          def failed? = outcome.is_a?(Validated::Invalid)

          # A row was not executed because one of its requirements failed.
          #
          # @return [Boolean]
          def skipped? = outcome.is_a?(Skipped)

          # @return [Object] the value produced by a passed row
          # @raise [RuntimeError] if the row did not produce a value
          def value!
            raise "row #{id.inspect} has no passed value" unless passed?

            outcome.value!
          end

          # @return [Object] the structured error of a failed row
          # @raise [RuntimeError] if the row did not fail
          def error
            raise "row #{id.inspect} has no failure" unless failed?

            outcome.error
          end

          # @return [Array<Object>] identities the row was waiting for
          def missing = skipped? ? outcome.missing : EMPTY_ARRAY

          # @return [String]
          def inspect
            "#{self.class.name.split("::").last}(#{id.inspect}, #{outcome.inspect})"
          end
          alias_method :to_s, :inspect
        end

        # Marker for a row whose requirements were not satisfied.
        #
        # @api public
        class Skipped
          include Dry::Equalizer(:missing)

          # @return [Array<Object>] identities that had no usable outcome
          attr_reader :missing

          # @param missing [Array<Object>]
          def initialize(missing)
            @missing = missing
          end

          # @return [String]
          def inspect = "Skipped(#{missing.inspect})"
          alias_method :to_s, :inspect
        end

        # Runs a batch of independent validation actions.
        #
        # Every action is invoked exactly once. Rows may declare the other
        # identities they read through `depends:`. A dependency without a
        # passed value makes the row skipped instead of running it; rows
        # without (fully satisfied) dependencies always run.
        #
        # @param actions [Hash{Object => #call}] identities mapped to
        #   actions returning a {Validated} value
        # @param dependencies [Hash{Object => Array<Object>}] optional map
        #   of row identity to the identities it requires
        # @return [Trial]
        def self.run(actions, dependencies = EMPTY_HASH)
          entries = []
          actions.each do |id, action|
            required = dependencies.fetch(id, EMPTY_ARRAY)
            missing = required.reject { |dep_id| entries.any? { |entry| entry.id == dep_id && entry.passed? } }

            if missing.empty?
              entries << Entry.new(id, action.call)
            else
              entries << Entry.new(id, Skipped.new(missing))
            end
          end
          new(entries)
        end

        # @param entries [Array<Entry>] outcomes in input order
        def initialize(entries)
          @entries = entries.dup.freeze
        end

        # @return [Array<Entry>] all row outcomes in input order
        attr_reader :entries

        # @return [Array<Entry>] rows that passed
        def passed_entries = entries.select(&:passed?)

        # @return [Array<Entry>] rows that failed on their own
        def failed_entries = entries.select(&:failed?)

        # @return [Array<Entry>] rows that were not executed
        def skipped_entries = entries.select(&:skipped?)

        # Alias kept for readability at call sites that think in rows.
        alias_method :skipped, :skipped_entries

        # @return [Boolean] whether every executed row passed and no row
        #   was left pending
        def passed? = entries.all?(&:passed?)

        # @return [Boolean]
        def failed? = !passed?

        # @param id [Object]
        # @return [Entry, nil]
        def entry(id) = entries.find { |entry| entry.id == id }

        # @param id [Object]
        # @return [Boolean] whether the given row produced a reusable value
        def row_passed?(id)
          entry = entry(id)
          !entry.nil? && entry.passed?
        end

        # Reads the value previously produced for a passed row.
        #
        # @param id [Object]
        # @return [Object]
        # @raise [KeyError] if the row has no passed outcome to reuse
        def value(id)
          entry = entry(id)
          raise KeyError, "no passed value for row #{id.inspect}" if entry.nil? || !entry.passed?

          entry.value!
        end

        # Identity-keyed values produced in this round.
        #
        # @return [Hash{Object => Object}]
        def passed
          passed_entries.each_with_object({}) { |entry, acc| acc[entry.id] = entry.value! }
        end

        # Structured errors of the rows that failed, each kept in its own
        # slot so multi-item errors and same-named fields never merge.
        #
        # @return [Hash{Object => Object}]
        def errors
          failed_entries.each_with_object({}) { |entry, acc| acc[entry.id] = entry.error }
        end

        # Structured summary suitable for pre-check screens.
        #
        # By default every failure is reduced to its row identity, matching
        # the "which rows need editing" view; pass `errors: true` to keep the
        # full structured error of each row instead. Pending rows are only
        # present when there is at least one of them.
        #
        # @param errors [Boolean] keep full failure payloads
        # @return [Hash]
        def summary(errors: false)
          summary = { passed: passed, failed: failed_summary(errors) }
          summary[:skipped] = skipped_entries.map(&:id) unless skipped_entries.empty?
          summary
        end

        # Preserves the old "all or nothing" contract: a successful round
        # becomes Success and any failure keeps producing the same
        # aggregated Failure value as {Validated#to_result}. Skipped rows
        # are ignored here on purpose, they are reported through {#summary}.
        #
        # @return [Result::Success, Result::Failure]
        def to_result
          if failed?
            combined = failed_entries.map(&:error).reduce { |acc, error| acc + error }
            Result::Failure.new(combined, RightBiased::Left.trace_caller)
          else
            Result::Success.new(passed_entries.map(&:value!))
          end
        end

        # Re-runs only the rows affected by a local edit.
        #
        # Passed rows whose input is untouched are served from the previous
        # round, so their business rules are not executed again. Rows that
        # changed, previously failed rows that are re-submitted, and rows
        # whose requirements are no longer satisfied are recomputed; rows
        # depending on a recomputed row run again as well. An affected row
        # without an action in `actions` keeps its previous outcome, which
        # lets callers re-send only the rows they actually edited.
        #
        # @param changed [Array<Object>] identities whose input changed
        # @param actions [Hash{Object => #call}] actions for this round,
        #   typically only the edited rows plus the rows they affect
        # @param dependencies [Hash{Object => Array<Object>}]
        # @return [Trial]
        def rerun(changed, actions, dependencies = EMPTY_HASH)
          changed_ids = Array(changed)
          affected = affected_ids(changed_ids, dependencies)
          previous = entries.each_with_object({}) { |entry, acc| acc[entry.id] = entry }
          recomputed = {}

          carried = entries.map do |entry|
            next entry unless affected.include?(entry.id)

            required = dependencies.fetch(entry.id, EMPTY_ARRAY)
            missing = required.reject { |id| requirement_available?(id, affected, actions, previous, recomputed) }
            if missing.empty?
              if actions.key?(entry.id)
                updated = Entry.new(entry.id, actions.fetch(entry.id).call)
                recomputed[entry.id] = updated
                updated
              else
                entry
              end
            else
              pending = Entry.new(entry.id, Skipped.new(missing))
              recomputed[entry.id] = pending
              pending
            end
          end

          new_ids = actions.keys - carried.map(&:id)
          if new_ids.empty?
            self.class.new(carried)
          else
            added = build_entries(new_ids, actions, dependencies, carried)
            self.class.new(carried + added)
          end
        end

        # @return [String]
        def inspect = "Trial(#{entries.inspect})"
        alias_method :to_s, :inspect

        private

        def failed_summary(full_errors)
          failed_entries.map { |entry| full_errors ? { id: entry.id, error: entry.error } : entry.id }
        end

        # A requirement is usable when its current outcome is a passed one.
        # Outcomes produced in this round take precedence, so a recomputed
        # dependency that fails blocks its dependents; untouched rows fall
        # back to the previous round's receipt.
        def requirement_available?(id, affected, actions, previous, recomputed)
          if recomputed.key?(id)
            recomputed[id].passed?
          elsif affected.include?(id)
            false
          elsif previous[id]
            previous[id].passed?
          else
            actions.key?(id)
          end
        end

        def affected_ids(changed_ids, dependencies)
          affected = changed_ids.dup
          loop do
            dependents = dependencies.select { |_, required| (required & affected).any? }.keys
            break if (dependents - affected).empty?

            affected.concat(dependents - affected)
          end
          affected
        end

        # Builds entries for rows not seen in the previous round, reusing the
        # already computed entries as visible requirements so a new row can
        # depend on an existing one.
        def build_entries(ids, actions, dependencies, available_entries)
          ids.each_with_object([]) do |id, built|
            required = dependencies.fetch(id, EMPTY_ARRAY)
            known = available_entries + built
            missing = required.reject { |dep_id| known.any? { |entry| entry.id == dep_id && entry.passed? } }

            if missing.empty?
              built << Entry.new(id, actions.fetch(id).call)
            else
              built << Entry.new(id, Skipped.new(missing))
            end
          end
        end

      end
    end
  end
end
