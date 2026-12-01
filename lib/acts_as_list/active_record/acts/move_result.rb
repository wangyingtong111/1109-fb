# frozen_string_literal: true

module ActiveRecord
  module Acts
    module List
      # Describes a single position change attempted as part of a move.
      #
      # +target+ is the record whose position was being changed, +action+ is
      # the kind of position write (e.g. <tt>:temporary</tt>, <tt>:shuffle</tt>,
      # <tt>:final</tt>) and +from+/+to+ describe the positions involved.
      class MoveAction
        attr_reader :target, :action, :from, :to

        def initialize(target:, action:, from:, to:)
          @target = target
          @action = action
          @from = from
          @to = to
        end

        def inspect
          "#<#{self.class.name} action=#{action.inspect} target=#{target.class.name}##{target.id} from=#{from.inspect} to=#{to.inspect}>"
        end
      end

      # Receipt returned by the safe move path (see
      # ActiveRecord::Acts::List::InstanceMethods#move_to).
      #
      # A successful move responds truthfully to +success?+, while a failed
      # move carries the original exception, the point of failure and the
      # scope of the transaction so callers can report the problem and retry.
      class MoveResult
        attr_reader :record, :target_position, :old_position, :error, :failed_action, :actions

        def initialize(record:, target_position:, old_position:, error: nil, failed_action: nil, actions: [])
          @record = record
          @target_position = target_position
          @old_position = old_position
          @error = error
          @failed_action = failed_action
          @actions = actions
        end

        def success?
          error.nil?
        end

        def failure?
          !success?
        end

        # Records that had their positions touched by the transaction. On
        # failure these rows are rolled back, but the list is useful for
        # reporting the blast radius of the attempt.
        def affected_records
          actions.map(&:target).uniq
        end

        def inspect
          if success?
            "#<#{self.class.name} success record=#{record.class.name}##{record.id} position=#{target_position} actions=#{actions.size}>"
          else
            "#<#{self.class.name} failure record=#{record.class.name}##{record.id} old_position=#{old_position.inspect} target_position=#{target_position.inspect} failed_action=#{failed_action.inspect} error=#{error.class}: #{error.message}>"
          end
        end
      end

      # Raised by the bang variant of the safe move path when the move
      # transaction could not be completed. The original failure is available
      # via +#result+ and +#cause+.
      class MoveFailed < StandardError
        attr_reader :result

        def initialize(result)
          @result = result
          super("acts_as_list move of #{result.record.class.name}##{result.record.id} to position #{result.target_position.inspect} failed at #{result.failed_action.inspect}: #{result.error.message}")
        end
      end
    end
  end
end
