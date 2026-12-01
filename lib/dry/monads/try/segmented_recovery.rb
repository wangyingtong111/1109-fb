# frozen_string_literal: true

module Dry
  module Monads
    class Try
      # Marker returned by a recovery stage when the run succeeded structurally
      # but still needs a human to review missing materials.
      #
      # @api public
      class ManualReview
        attr_reader :reason, :missing, :details

        def initialize(reason = :missing_materials, missing: [], **details)
          @reason = reason.to_sym
          @missing = Array(missing).freeze
          @details = details.freeze
        end

        def manual_review? = true
        alias needs_manual? manual_review?

        def to_h
          { reason: reason, missing: missing, **details }
        end

        def to_s = "Try::ManualReview(#{reason}: #{missing.inspect})"
        alias inspect to_s
      end

      # Immutable-looking snapshot of one named stage.
      #
      # @api public
      class Stage
        attr_reader :name, :status, :value, :exception, :checkpoint

        def initialize(name:, status:, value: Undefined, exception: nil, checkpoint: nil)
          @name = name.to_sym
          @status = status.to_sym
          @value = value
          @exception = exception
          @checkpoint = checkpoint
        end

        def self.success(name, value = Undefined, checkpoint: nil)
          new(name: name, status: :success, value: value, checkpoint: checkpoint)
        end

        def self.failure(name, exception, checkpoint: nil)
          new(name: name, status: :failure, exception: exception, checkpoint: checkpoint)
        end

        def success? = status == :success
        def failure? = status == :failure
        def checkpoint? = !checkpoint.nil?
        def exception_class = exception&.class

        def to_h
          {
            name: name,
            status: status,
            value: value,
            exception: exception,
            checkpoint: checkpoint
          }
        end

        def to_s
          if failure?
            "Try::Stage(#{name}:failure(#{exception.class}: #{exception.message}))"
          else
            "Try::Stage(#{name}:success(#{value.inspect}))"
          end
        end
        alias inspect to_s
      end

      # Routing decision used to resume an interrupted segmented recovery.
      #
      # @api public
      class ResumePlan
        attr_reader :stage, :mode, :checkpoint

        def initialize(stage:, mode:, checkpoint: nil)
          @stage = stage.to_sym
          @mode = mode.to_sym
          @checkpoint = checkpoint
        end

        def continue? = mode == :continue
        def retry? = mode == :retry
        def recheck? = mode == :recheck

        def to_s = "Try::ResumePlan(#{stage}:#{mode})"
        alias inspect to_s
      end

      # One execution attempt of a {RecoveryStage}.
      class RecoveryRun
        attr_reader :outcome, :credential

        def initialize(outcome, credential)
          @outcome = outcome
          @credential = credential
        end

        def succeeded? = outcome.value?
        def failed? = outcome.error?
        def exception = outcome.exception
      end

      # A failure exception bound to the stage and attempt that produced it.
      class RecoverySource
        attr_reader :stage, :exception, :attempt, :credential

        def initialize(stage, run, attempt)
          @stage = stage.to_sym
          @exception = run.exception
          @attempt = attempt
          @credential = run.credential
        end

        def to_ary = [stage, exception]
        def first = stage
        def last = exception

        def ==(other)
          return false unless other.is_a?(::Array) && other.size == 2

          stage == other[0] && exception == other[1]
        end
        alias eql? ==

        def hash = [stage, exception].hash

        def to_h
          {
            stage: stage,
            exception: exception.class.name,
            message: exception.message,
            attempt: attempt,
            credential: credential
          }
        end
      end

      # A named execution segment with its latest Try outcome and run history.
      class RecoveryStage
        attr_reader :name, :exceptions, :runs, :credential
        attr_accessor :callable
        attr_writer :credential

        def initialize(name, callable = nil, exceptions = DEFAULT_EXCEPTIONS, credential: nil)
          @name = name.to_sym
          @callable = callable
          @exceptions = exceptions
          @credential = credential
          @runs = []
          @outcome = nil
        end

        def run!(*arguments)
          outcome = callable ? Try.run(exceptions, -> { callable.call(*arguments) }) : nil
          record(outcome) if outcome
          outcome
        end

        def record(outcome)
          @outcome = outcome
          runs << RecoveryRun.new(outcome, credential)
          outcome
        end

        def latest_run = runs.last
        def outcome = @outcome
        def exception = outcome&.exception
        def value = succeeded? ? outcome.value! : nil
        def succeeded? = outcome&.value? == true
        def failed? = outcome&.error? == true
        def pending? = outcome.nil?

        def failure_sources
          runs.each_with_index.filter_map do |run, index|
            RecoverySource.new(name, run, index + 1) if run.failed?
          end
        end

        def to_h
          {
            name: name,
            status: status,
            attempts: runs.size,
            credential: credential,
            exception: exception&.class&.name,
            message: exception&.message,
            value: succeeded? ? value : nil
          }
        end

        private

        def status
          return :pending if pending?
          return :succeeded if succeeded?
          return :failed if failed?
          :unknown
        end
      end

      # The optional segmented recovery receipt.
      #
      # Every stage outcome is retained in order. A later recovery failure never
      # replaces the original check cause, and a later successful retry does not
      # erase the earlier failure sources.
      #
      # @api public
      class SegmentedRecovery < Try
        MANUAL_REASONS = %i[
          missing_materials
          awaiting_materials
          material_missing
          needs_materials
          manual_review
        ].freeze

        attr_reader :record_id, :primary_stage, :recovery_stage, :stages, :status,
                    :manual, :extra_stages

        def initialize(primary_stage, recovery_stage = nil, record_id: nil,
                       status: nil, extra_stages: [])
          super()

          @primary_stage = primary_stage
          @recovery_stage = recovery_stage
          @extra_stages = Array(extra_stages)
          @stages = [primary_stage, recovery_stage].compact + @extra_stages
          @record_id = record_id
          @manual = manual_from_recovery
          @status = status || derive_status
        end

        alias primary primary_stage
        alias recovery recovery_stage

        def success? = status == :succeeded
        def value? = success?

        def manual_review? = status == :manual_review
        alias needs_manual? manual_review?

        def manual_review = @manual

        def recovery_failed? = status == :recovery_failed
        def primary_failed? = status == :primary_failed

        def failure? = recovery_failed? || primary_failed?
        alias error? failure?

        # Vocabulary used by callers that prefer the three terminal states
        # `:success`, `:failed` and `:needs_manual`.
        def state
          case status
          when :succeeded then :success
          when :manual_review then :needs_manual
          when :recovery_failed, :primary_failed then :failed
          else status
          end
        end

        def recovered?
          success? && primary_stage.failed? && recovery_stage&.succeeded?
        end

        def definite_success? = success?

        def value!
          raise UnwrapError, self unless success?

          final_value
        end

        def value_or(default = nil, &block)
          return final_value if success?

          block_given? ? yield(self) : default
        end

        def final_value
          return recovery_stage.value if recovery_stage&.succeeded?

          primary_stage.value
        end

        # The active exception for code that quacks like a Try failure. Historical
        # causes remain available through the stage-specific accessors and sources.
        def exception
          return nil if success? || manual_review?

          failure_sources.last&.exception
        end

        def primary_exception = primary_stage.exception
        alias check_exception primary_exception
        alias original_exception primary_exception
        alias check_error primary_exception

        def recovery_exception
          recovery_stage&.failure_sources&.last&.exception || recovery_stage&.exception
        end
        alias remedy_exception recovery_exception
        alias remediation_exception recovery_exception
        alias repair_exception recovery_exception
        alias recovery_error recovery_exception
        alias remediation_error recovery_exception

        def failure_sources
          stages.flat_map do |stage|
            if stage.respond_to?(:failure_sources)
              stage.failure_sources
            elsif stage.failure?
              run = RecoveryRun.new(Try::Error.new(stage.exception), stage.checkpoint)
              [RecoverySource.new(stage.name, run, stages.index(stage) + 1)]
            else
              []
            end
          end
        end
        alias sources failure_sources

        def causes = failure_sources.map(&:exception)
        def names = stages.map(&:name)

        def stage(name)
          stages.find { |candidate| candidate.name.to_sym == name.to_sym }
        end
        alias [] stage

        def next_stage
          case status
          when :recovery_failed then recovery_stage.name
          when :primary_failed then primary_stage.name
          when :manual_review then :manual_review
          end
        end
        alias retry_stage next_stage
        alias resume_stage next_stage

        def refresh!
          @manual = manual_from_recovery
          @status = derive_status
          self
        end

        def retry_stage!(name = next_stage, &block)
          target = stage(name)
          raise ArgumentError, "Unknown recovery stage: #{name.inspect}" unless target

          if target.is_a?(RecoveryStage)
            target.callable = block if block_given?
            target.run!
          elsif block_given?
            result = Try.run(DEFAULT_EXCEPTIONS, block)
            replacement = RecoveryStage.new(name)
            replacement.record(result)
            @extra_stages.reject! { |candidate| candidate.name == name }
            @stages.reject! { |candidate| candidate.name == name }
            @extra_stages << replacement
            @stages << replacement
          end

          refresh!
        end

        def retry_recovery!(&block) = retry_stage!(recovery_stage.name, &block)
        def retry_primary!(&block) = retry_stage!(primary_stage.name, &block)

        # Appends a stage snapshot while preserving all earlier sources.
        def append_stage(stage)
          target = stage(stage.name)

          if target.is_a?(RecoveryStage)
            outcome =
              if stage.success?
                Try::Value.new(DEFAULT_EXCEPTIONS, stage.value)
              else
                Try::Error.new(stage.exception)
              end
            target.record(outcome)
          else
            @extra_stages << stage
            @stages << stage
          end

          refresh!
          self
        end
        alias add_stage append_stage

        def resume_plan(checkpoint: Undefined)
          target_name = next_stage
          return nil if target_name.nil? || target_name == :manual_review

          target = stage(target_name)
          current = Undefined.equal?(checkpoint) ? target&.credential : checkpoint

          if current.nil?
            ResumePlan.new(stage: target_name, mode: :retry)
          elsif checkpoint_valid?(current)
            ResumePlan.new(stage: target_name, mode: :continue, checkpoint: current)
          else
            ResumePlan.new(stage: primary_stage.name, mode: :recheck, checkpoint: current)
          end
        end

        # Converts a terminal receipt to Result. Success contains the final value;
        # failure carries the receipt itself so both stage causes remain available.
        def to_result
          result = ::Dry::Monads::Result

          if success?
            result::Success.new(final_value)
          else
            result::Failure.new(self)
          end
        end

        def manual_signal?(value)
          return true if value.is_a?(ManualReview)
          return true if value.respond_to?(:manual_review?) && value.manual_review?

          if defined?(::Dry::Monads::Result) && value.is_a?(::Dry::Monads::Result::Failure)
            failure = value.failure
            return true if failure.is_a?(ManualReview)
            return true if failure.is_a?(Symbol) && MANUAL_REASONS.include?(failure)
          end

          false
        end

        def to_h
          {
            record_id: record_id,
            status: status,
            state: state,
            next_stage: next_stage,
            primary: primary_stage.to_h,
            recovery: recovery_stage&.to_h,
            sources: failure_sources.map(&:to_h)
          }
        end

        def to_s
          source_summary = failure_sources.map { |source| "#{source.stage}:#{source.exception.class}" }.join(", ")
          "Try::SegmentedRecovery(#{status}, sources=[#{source_summary}], next=#{next_stage.inspect})"
        end
        alias inspect to_s

        private

        def manual_from_recovery
          value = recovery_stage&.value
          manual_signal?(value) ? value : nil
        end

        def derive_status
          if recovery_stage
            return :recovery_failed if recovery_stage.failed?
            return :manual_review if manual_signal?(recovery_stage.value)
            return :succeeded if recovery_stage.succeeded?
          elsif primary_stage.failed?
            return :primary_failed
          elsif primary_stage.succeeded?
            return :succeeded
          end

          :pending
        end

        def checkpoint_valid?(checkpoint)
          !checkpoint.respond_to?(:valid?) || checkpoint.valid?
        end
      end

      Receipt = SegmentedRecovery
      SegmentedReceipt = SegmentedRecovery

      class Value
        def recover_segmented(*_errors, **_options, &) = self
        alias segmented_recover recover_segmented
        alias recover_with_receipt recover_segmented
        alias recover_segments recover_segmented
      end

      class Error
        # Runs the original stage followed by a named recovery stage and returns
        # a {SegmentedRecovery} receipt. Exceptions outside `errors` propagate,
        # preserving the ordinary Try rescue contract.
        def recover_segmented(*errors, primary_stage: :check, recovery_stage: :remedy,
                             record_id: nil, &block)
          raise ArgumentError, "A recovery block is required" unless block

          classes = errors.empty? ? DEFAULT_EXCEPTIONS : errors.flatten
          return self unless classes.any? { _1 === exception }

          primary = RecoveryStage.new(primary_stage)
          primary.record(self)

          recovery = RecoveryStage.new(recovery_stage, nil, classes)
          recovery.callable = -> { invoke_recovery_block(block, exception, recovery) }
          recovery.run!

          SegmentedRecovery.new(primary, recovery, record_id: record_id)
        end

        # Compatibility name for the stage-oriented segmented recovery API.
        def recover_segments(*errors, name: :remediation, primary_name: :check,
                             record_id: nil, &block)
          recover_segmented(
            *errors,
            primary_stage: primary_name,
            recovery_stage: name,
            record_id: record_id,
            &block
          )
        end

        alias segmented_recover recover_segmented
        alias recover_with_receipt recover_segmented

        private

        def invoke_recovery_block(block, error, stage)
          parameter_types = block.parameters.map(&:first)
          positional_count = block.parameters.count do |parameter_type, _name|
            %i[req opt rest].include?(parameter_type)
          end

          if parameter_types.empty? || positional_count.zero?
            block.call
          elsif parameter_types.include?(:rest) || positional_count >= 2
            block.call(error, stage)
          else
            block.call(error)
          end
        end
      end
    end
  end
end
