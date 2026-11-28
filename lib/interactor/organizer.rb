module Interactor
  require "interactor/checkpoint"

  # Public: Interactor::Organizer methods. Because Interactor::Organizer is a
  # module, custom Interactor::Organizer classes should include
  # Interactor::Organizer rather than inherit from it.
  #
  # Examples
  #
  #   class MyOrganizer
  #     include Interactor::Organizer
  #
  #     organize InteractorOne, InteractorTwo
  #   end
  module Organizer
    Checkpoint = Interactor::Checkpoint unless const_defined?(:Checkpoint)
    CheckpointError = Interactor::CheckpointError unless const_defined?(:CheckpointError)
    InvalidCheckpoint = Interactor::InvalidCheckpoint unless const_defined?(:InvalidCheckpoint)
    CheckpointVersionMismatch = Interactor::CheckpointVersionMismatch unless const_defined?(:CheckpointVersionMismatch)
    CheckpointInputMismatch = Interactor::CheckpointInputMismatch unless const_defined?(:CheckpointInputMismatch)
    CheckpointUnconfirmed = Interactor::CheckpointUnconfirmed unless const_defined?(:CheckpointUnconfirmed)

    # Internal: Helpers used by Interactor::Checkpoint.
    def self.version_of(organizer)
      ClassMethods.version_of(organizer)
    end

    def self.organized_names_of(organizer)
      ClassMethods.organized_names_of(organizer)
    end

    def self.checkpoint_inputs_of(organizer)
      ClassMethods.checkpoint_inputs_of(organizer)
    end

    # Internal: Install Interactor::Organizer's behavior in the given class.
    def self.included(base)
      base.class_eval do
        include Interactor

        extend ClassMethods
        include InstanceMethods
      end
    end

    # Internal: Interactor::Organizer class methods.
    module ClassMethods
      # Public: Declare Interactors to be invoked as part of the
      # Interactor::Organizer's invocation. These interactors are invoked in
      # the order in which they are declared.
      #
      # interactors - Zero or more (or an Array of) Interactor classes.
      #
      # Examples
      #
      #   class MyFirstOrganizer
      #     include Interactor::Organizer
      #
      #     organize InteractorOne, InteractorTwo
      #   end
      #
      #   class MySecondOrganizer
      #     include Interactor::Organizer
      #
      #     organize [InteractorThree, InteractorFour]
      #   end
      #
      # Returns nothing.
      def organize(*interactors)
        @organized = interactors.flatten
      end

      # Public: Read or set the organizer version. Checkpoints remember the
      # version of the organizer that produced them and are rejected when the
      # version changes before they are resumed.
      #
      # value - An optional version value. When omitted the current version is
      #         returned.
      #
      # Returns the current version.
      def version(value = nil)
        if value.nil?
          @version ||= 1
        else
          @version = value
        end
      end

      def version=(value)
        @version = value
      end

      # Public: Alias for #version, used in checkpoint documentation.
      def checkpoint_version(value = nil)
        version(value)
      end

      def checkpoint_version=(value)
        self.version = value
      end
      alias organizer_version version
      alias organizer_version= version=

      # Public: Declare which context values form the upstream input of the
      # organizer. When declared, only these values are checked when a
      # checkpoint is resumed. Otherwise stable values supplied at the start
      # of the run are checked.
      #
      # keys - Zero or more Symbol/String field names.
      #
      # Returns an Array of Symbols.
      def checkpoint_inputs(*keys)
        if keys.empty?
          @checkpoint_inputs ||= []
        else
          @checkpoint_inputs = keys.flatten.map(&:to_sym)
        end
      end

      def checkpoint_inputs=(keys)
        @checkpoint_inputs = Array(keys).map(&:to_sym)
      end

      # Public: Declare an optional default breakpoint used by #checkpoint and
      # by calls made with checkpoint: true.
      def checkpoint_after(value = nil)
        if value.nil?
          @checkpoint_after
        else
          @checkpoint_after = value
        end
      end
      alias checkpoint_at checkpoint_after

      # Internal: An Array of declared Interactors to be invoked.
      #
      # Examples
      #
      #   class MyOrganizer
      #     include Interactor::Organizer
      #
      #     organize InteractorOne, InteractorTwo
      #   end
      #
      #   MyOrganizer.organized
      #   # => [InteractorOne, InteractorTwo]
      #
      # Returns an Array of Interactor classes or an empty Array.
      def organized
        @organized ||= []
      end

      # Public: Invoke an Interactor. In addition to the normal context
      # argument, organizers accept checkpoint options.
      #
      # checkpoint_after - Pause after this many confirmed steps and expose the
      #                    checkpoint as context.checkpoint.
      # resume           - Resume a previously saved checkpoint.
      #
      # Returns the resulting Interactor::Context.
      def call(context = {}, **options)
        if context.is_a?(Checkpoint)
          return resume(context, options)
        end

        base, organizer_options = split_checkpoint_options(context, options)
        instance = new(base)
        instance.__send__(:_organizer_options=, organizer_options) unless organizer_options.empty?
        instance.run
        instance.context
      end

      # Public: Same as #call, but raises Interactor::Failure when the context
      # fails.
      def call!(context = {}, **options)
        if context.is_a?(Checkpoint)
          return resume!(context, options)
        end

        base, organizer_options = split_checkpoint_options(context, options)
        instance = new(base)
        instance.__send__(:_organizer_options=, organizer_options) unless organizer_options.empty?
        instance.run!
        instance.context
      end

      # Public: Run an organizer until a checkpoint and save it.
      #
      # context - The initial context Hash or Interactor::Context.
      # after   - Number of confirmed steps to run (default: 1).
      # before  - Save an unconfirmed checkpoint before this 1-based step.
      #
      # Returns an Interactor::Checkpoint.
      def checkpoint(context = {}, **options)
        if options.key?(:input) && (context.nil? || context == {})
          context = options.delete(:input)
        end

        before = options.delete(:before)
        after = options.delete(:after)
        after = options.delete(:at) if after.nil?
        after = options.delete(:checkpoint_after) if after.nil?

        if before
          checkpoint_before(context, before)
        else
          result = call(context, **options.merge(checkpoint_after: after || checkpoint_after || 1))
          result.checkpoint
        end
      end
      alias save_checkpoint checkpoint
      alias checkpoint! checkpoint
      alias save_checkpoint! checkpoint
      alias pause checkpoint

      # Public: Resume a checkpoint. The remaining organizer steps are run and
      # previously confirmed steps are not repeated.
      #
      # Returns an Interactor::Context. Invalid checkpoints return a failed
      # context whose checkpoint_error identifies the reason.
      def resume(checkpoint, context = {}, **options)
        if options.key?(:input) && (context.nil? || context == {})
          context = options.delete(:input)
        end

        instance = build_resume_instance(checkpoint, context, options)
        instance.run
        instance.context
      end
      alias restore resume
      alias restore_checkpoint resume
      alias resume_checkpoint resume
      alias resume_from resume
      alias restore_from resume
      alias continue resume

      # Public: Resume a checkpoint and raise Interactor::CheckpointError for a
      # rejected checkpoint or Interactor::Failure for a failed step.
      def resume!(checkpoint, context = {}, **options)
        if options.key?(:input) && (context.nil? || context == {})
          context = options.delete(:input)
        end

        checkpoint = Checkpoint.coerce(checkpoint, self)
        base, = split_checkpoint_options(context, options)
        reason = checkpoint.rejection_reason(self, base)
        raise Checkpoint.error_for(reason, checkpoint) if reason

        instance = build_resume_instance(checkpoint, context, options)
        instance.run!
        instance.context
      end
      alias restore! resume!
      alias restore_checkpoint! resume!
      alias resume_checkpoint! resume!
      alias resume_from! resume!
      alias continue! resume!

      # Public: Load a checkpoint serialized by Checkpoint#dump/to_json.
      def load_checkpoint(payload)
        Checkpoint.load(payload, self)
      end

      # Internal: Used by Checkpoint validation.
      def organized_names
        organized.map { |interactor| interactor.respond_to?(:name) ? interactor.name.to_s : interactor.to_s }
      end

      # Internal: Used by Checkpoint validation.
      def checkpoint_inputs_for_validation
        checkpoint_inputs
      end

      private

      def build_resume_instance(checkpoint, context, options)
        checkpoint = Checkpoint.coerce(checkpoint, self)
        base, resume_options = split_checkpoint_options(context, options)
        instance = new(base)
        instance.__send__(:_organizer_options=, resume_options.merge(resume: checkpoint))
        instance
      end

      def checkpoint_before(context, index)
        index = Integer(index)
        index = 1 if index < 1
        target = Interactor::Context.build(context)
        input = Checkpoint.snapshot_input(target)
        completed = index - 1
        Checkpoint.new(
          organizer: self,
          version: version,
          completed: completed,
          status: :started,
          input: input,
          data: input,
          step: step_name(organized[completed]),
          organized_names: organized_names,
          input_keys: checkpoint_inputs,
          label: "before:#{index}"
        )
      end

      def split_checkpoint_options(context, options)
        return [context, {}] if options.empty?

        organizer_options = {}
        business_inputs = {}

        options.each do |key, value|
          case key
          when :resume, :resume_from, :resume_checkpoint, :restore, :restore_from, :restore_checkpoint, :from
            if Checkpoint.checkpoint_like?(value)
              organizer_options[:resume] = value
            else
              business_inputs[key] = value
            end
          when :checkpoint
            if Checkpoint.checkpoint_like?(value)
              organizer_options[:resume] = value
            elsif value == true || value == :auto || value == "auto"
              organizer_options[:checkpoint_mode] = true
            else
              business_inputs[key] = value
            end
          when :checkpoint_mode
            organizer_options[:checkpoint_mode] = value
          when :confirm
            organizer_options[:confirmed] = value
          when :checkpoint_after, :checkpoint_at, :pause_after, :stop_after, :input_keys, :confirmed
            organizer_options[key] = value
          else
            business_inputs[key] = value
          end
        end

        base = if business_inputs.empty?
          context
        elsif context.is_a?(Hash)
          context.merge(business_inputs)
        elsif context.respond_to?(:to_h)
          context.to_h.merge(business_inputs)
        else
          context
        end

        [base, organizer_options]
      end

      def step_name(interactor)
        return nil unless interactor

        interactor.respond_to?(:name) ? interactor.name.to_s : interactor.to_s
      end
    end

    module ClassMethods
      # Internal: Compatibility helpers for checkpoint validation.
      def self.version_of(organizer)
        organizer.respond_to?(:version) ? organizer.version : 1
      end

      def self.organized_names_of(organizer)
        if organizer.respond_to?(:organized_names)
          organizer.organized_names
        else
          organizer.organized.map(&:to_s)
        end
      end

      def self.checkpoint_inputs_of(organizer)
        organizer.respond_to?(:checkpoint_inputs) ? organizer.checkpoint_inputs : []
      end
    end

    # Internal: Interactor::Organizer instance methods.
    module InstanceMethods
      attr_writer :_organizer_options

      # Internal: Invoke the organized Interactors. An Interactor::Organizer is
      # expected not to define its own "#call" method in favor of this default
      # implementation.
      #
      # Returns nothing.
      def call
        options = @_organizer_options || {}

        if options[:resume]
          resume_from_checkpoint(options[:resume])
        else
          run_organized(0, options)
        end
      end

      private

      def resume_from_checkpoint(checkpoint)
        checkpoint = Checkpoint.coerce(checkpoint, self.class)
        reason = checkpoint.rejection_reason(self.class, context)

        if reason
          context.fail!(
            checkpoint: checkpoint,
            checkpoint_status: :rejected,
            checkpoint_error: reason,
            checkpoint_reason: reason,
            checkpoint_exception: Checkpoint.error_for(reason, checkpoint),
            error: reason,
            message: Checkpoint.message_for(reason)
          )
        end

        checkpoint.restore_into(context)
        @_organizer_initial_input = Checkpoint.deep_copy(checkpoint.input)
        context.checkpoint = checkpoint
        context.checkpoint_status = :resumed
        run_organized(checkpoint.completed, {})
      end

      def run_organized(start_index, options)
        breakpoint = breakpoint_value(options)
        breakpoint = self.class.checkpoint_after if breakpoint.nil? && options[:checkpoint_mode]
        if @_organizer_initial_input.nil? && context.respond_to?(:to_h)
          @_organizer_initial_input = Checkpoint.snapshot_input(context)
        end

        if breakpoint && breakpoint_count?(breakpoint) && breakpoint <= 0
          pause_with_checkpoint(0, :confirmed, options)
          return
        end

        self.class.organized.each_with_index do |interactor, index|
          next if index < start_index

          interactor.call!(context)

          request = if context.respond_to?(:_take_checkpoint_request)
            context.__send__(:_take_checkpoint_request)
          end
          if request
            confirmed = request.fetch(:confirmed, true)
            pause_with_checkpoint(index + (confirmed ? 1 : 0), confirmed ? :confirmed : :started, request)
            return
          end

          if breakpoint_reached?(breakpoint, interactor, index)
            confirmed = options.fetch(:confirmed, true)
            pause_with_checkpoint(index + (confirmed ? 1 : 0), confirmed ? :confirmed : :started, options)
            return
          end
        end

        context.checkpoint_status = :completed if start_index.positive?
      end

      def pause_with_checkpoint(completed, status, options)
        checkpoint = Checkpoint.new(
          organizer: self.class,
          version: self.class.version,
          completed: completed,
          status: status,
          input: @_organizer_initial_input || {},
          data: Checkpoint.snapshot_data(context),
          step: next_step_name(completed),
          organized_names: self.class.organized_names,
          input_keys: options[:input_keys] || self.class.checkpoint_inputs,
          label: options[:label] || options[:name],
          called_instances: context._called
        )
        context.checkpoint = checkpoint
        context.checkpoint_status = :paused
      end

      def next_step_name(index)
        interactor = self.class.organized[index]
        return nil unless interactor

        interactor.respond_to?(:name) ? interactor.name.to_s : interactor.to_s
      end

      def breakpoint_value(options)
        options[:checkpoint_after] || options[:checkpoint_at] || options[:pause_after] || options[:stop_after]
      end

      def breakpoint_count?(value)
        value.is_a?(Integer) || !!(value.to_s =~ /\A\d+\z/)
      end

      def breakpoint_reached?(value, interactor, index)
        return false if value.nil?
        return Integer(value) == index + 1 if breakpoint_count?(value)
        return value.include?(index + 1) if value.is_a?(Array) && value.all? { |item| breakpoint_count?(item) }
        return value.include?(index + 1) if value.is_a?(Array) && value.all? { |item| item.is_a?(Integer) }

        if value.is_a?(Array)
          value.any? do |item|
            if item.is_a?(Class)
              interactor == item
            else
              step_name(interactor) == item.to_s || index.to_s == item.to_s || (index + 1).to_s == item.to_s
            end
          end
        elsif value.is_a?(Class)
          interactor == value
        else
          step_name(interactor) == value.to_s || index.to_s == value.to_s || (index + 1).to_s == value.to_s
        end
      end

      def step_name(interactor)
        interactor.respond_to?(:name) ? interactor.name.to_s : interactor.to_s
      end
    end
  end
end
