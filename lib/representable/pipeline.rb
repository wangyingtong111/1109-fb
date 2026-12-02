module Representable
  # Allows to implement a pipeline of filters where a value gets passed in and the result gets
  # passed to the next callable object.
  class Pipeline < Array
    Stop = Class.new

    class ConfigurationError < ArgumentError
    end

    class StepNotFound < ConfigurationError
    end

    class AmbiguousStep < ConfigurationError
    end

    # A named step. The name is only used for configuration-time updates and
    # inspection; at runtime the callable behaves like any other filter.
    class Step
      attr_reader :name, :function

      def initialize(name, function=nil, &block)
        @name     = name.to_s
        @function = function || block

        raise ArgumentError, "A pipeline step requires a callable." unless @function.respond_to?(:call)
      end

      def call(input, options)
        function.call(input, options)
      end

      def inspect
        "#<Representable::Pipeline::Step #{name}>"
      end
    end

    # Operations are configuration instructions for updating an inherited
    # pipeline. They are never part of an executable pipeline.
    class Replace
      attr_reader :target, :function, :occurrence, :index

      def initialize(target, function, occurrence: nil, index: nil)
        raise ArgumentError, "A replacement step requires a callable." unless function.respond_to?(:call)

        @target     = target
        @function   = function
        @occurrence = occurrence
        @index      = index
      end
    end

    class Delete
      attr_reader :target, :occurrence, :index

      def initialize(target=nil, occurrence: nil, index: nil)
        if target.is_a?(Integer) && index.nil?
          index, target = target, nil
        end

        @target     = target
        @occurrence = occurrence
        @index      = index
      end
    end

    class Append
      attr_reader :function, :name

      def initialize(function, name: nil)
        @function = function
        @name     = name && name.to_s
      end
    end

    class << self
      def step_name(step)
        return step.name if step.is_a?(Step)
        return step.name if step.is_a?(Append) && step.name
        return step.filter_name.to_s if step.respond_to?(:filter_name) && step.filter_name
        return step.name.to_s if step.is_a?(Module) && step.name

        nil
      end

      def update(base, replacement, stage: nil, property: nil)
        base = Pipeline[*base]
        return base if replacement.nil?

        operations = operations_for(replacement)
        plain      = operations.select { |operation| plain_filter?(operation) }

        result = replace_prefix(base, plain) if plain.any?
        result ||= base

        operations.each do |operation|
          next if plain_filter?(operation)

          result = apply_operation(result, operation, stage: stage, property: property)
        end

        Pipeline[*result]
      end

      def operations_for(replacement)
        case replacement
        when Replace, Delete, Append, Step
          [replacement]
        when ::Hash
          operations_from_hash(replacement)
        else
          Array(replacement).flat_map do |value|
            value.is_a?(::Hash) ? operations_from_hash(value) : [value]
          end
        end
      end

      def replace(base, target, function, **options)
        update(base, Replace.new(target, function, **options))
      end

      def delete(base, target=nil, **options)
        update(base, Delete.new(target, **options))
      end

      def append(base, function, name: nil)
        update(base, Append.new(function, name: name))
      end

    private
      def plain_filter?(operation)
        !operation.is_a?(Replace) &&
          !operation.is_a?(Delete) &&
          !operation.is_a?(Append) &&
          !operation.is_a?(Step)
      end

      def replace_prefix(base, filters)
        Pipeline[*filters, *base[filters.length..]]
      end

      def operations_from_hash(hash)
        if hash.has_key?(:replace)
          replace_operations_from_hash(hash)
        elsif hash.has_key?(:delete) || hash.has_key?(:remove)
          delete_operations_from_hash(hash)
        elsif hash.has_key?(:append)
          [append_operation(hash[:append], hash[:name])]
        else
          hash.map { |name, function| Replace.new(name, function) }
        end
      end

      def replace_operations_from_hash(hash)
        specification = hash[:replace]
        replacement   = hash[:with] || hash[:function] || hash[:replacement]
        occurrence    = hash[:occurrence]
        index         = hash[:index]

        if specification.is_a?(::Hash)
          target      = specification[:target] || specification[:name]
          step_index  = specification[:index] || index
          step_occur  = specification[:occurrence] || occurrence
          function    = specification[:with] || specification[:function] || specification[:replacement] || replacement

          if target || function
            [Replace.new(target, function, occurrence: step_occur, index: step_index)]
          else
            specification.each_with_object([]) do |(step_name, step_function), operations|
              next if [:occurrence, :index].include?(step_name)

              operations << Replace.new(step_name, step_function)
            end
          end
        elsif specification.is_a?(Array)
          specification.map do |operation|
            if operation.is_a?(Replace)
              operation
            elsif operation.is_a?(::Hash)
              target     = operation[:target] || operation[:name]
              function   = operation[:with] || operation[:function] || operation[:replacement] || replacement
              Replace.new(
                target,
                function,
                occurrence: operation[:occurrence] || occurrence,
                index: operation[:index] || index
              )
            else
              Replace.new(operation, replacement, occurrence: occurrence, index: index)
            end
          end
        else
          [Replace.new(specification, replacement, occurrence: occurrence, index: index)]
        end
      end

      def delete_operations_from_hash(hash)
        specification = hash.has_key?(:delete) ? hash[:delete] : hash[:remove]

        if specification.is_a?(::Hash)
          [Delete.new(
            specification[:target] || specification[:name],
            occurrence: specification[:occurrence] || hash[:occurrence],
            index: specification[:index] || hash[:index]
          )]
        elsif specification.is_a?(Array)
          specification.map do |name|
            Delete.new(name, occurrence: hash[:occurrence], index: hash[:index])
          end
        else
          [Delete.new(specification, occurrence: hash[:occurrence], index: hash[:index])]
        end
      end

      def append_operation(function, name)
        function = Step.new(name, function) if name
        Append.new(function, name: name)
      end

      def apply_operation(pipeline, operation, stage:, property:)
        case operation
        when Replace
          replace_step(pipeline, operation, stage: stage, property: property)
        when Delete
          delete_step(pipeline, operation, stage: stage, property: property)
        when Append
          append_step(pipeline, operation)
        when Step
          replace_step(pipeline, Replace.new(operation.name, operation.function), stage: stage, property: property)
        else
          pipeline
        end
      end

      def replace_step(pipeline, operation, stage:, property:)
        index = target_index(pipeline, operation, stage: stage, property: property)
        name  = step_name(pipeline[index])
        function = operation.function
        function = Step.new(name, function) if name && !function.is_a?(Step)

        pipeline[index] = function
        pipeline
      end

      def delete_step(pipeline, operation, stage:, property:)
        index = target_index(pipeline, operation, stage: stage, property: property)
        pipeline.delete_at(index)
        pipeline
      end

      def append_step(pipeline, operation)
        function = operation.function
        function = Step.new(operation.name, function) if operation.name && !function.is_a?(Step)
        pipeline << function
        pipeline
      end

      def target_index(pipeline, operation, stage:, property:)
        return validate_index(pipeline, operation.index, stage: stage, property: property) if operation.index

        if operation.target.nil?
          raise StepNotFound, missing_step_message(stage, property, "an unspecified step")
        end

        indexes = matching_indexes(pipeline, operation.target, stage: stage, property: property)

        if pipeline.empty? || indexes.empty?
          raise StepNotFound, missing_step_message(stage, property, operation.target)
        end

        if operation.occurrence
          index = operation.occurrence - 1
          unless index >= 0 && indexes[index]
            raise StepNotFound, missing_step_message(stage, property, operation.target, operation.occurrence)
          end

          return indexes[index]
        end

        if indexes.length > 1
          raise AmbiguousStep, "Representable: #{stage_label(stage, property)} step #{operation.target.inspect} appears #{indexes.length} times; specify :occurrence or :index."
        end

        indexes.first
      end

      def validate_index(pipeline, index, stage:, property:)
        unless index >= 0 && index < pipeline.length
          raise StepNotFound, missing_step_message(stage, property, "index #{index}")
        end

        index
      end

      def matching_indexes(pipeline, target, stage:, property:)
        pipeline.each_index.select do |index|
          step_matches?(pipeline[index], target)
        end
      end

      def step_matches?(step, target)
        return false if target.nil?
        return true if step.equal?(target)

        name = step_name(step)
        return false unless name

        name == target.to_s
      end

      def missing_step_message(stage, property, target, occurrence=nil)
        target = "#{target} (occurrence #{occurrence})" if occurrence
        "Representable: #{stage_label(stage, property)} step #{target.inspect} was not found."
      end

      def stage_label(stage, property)
        [stage && ":#{stage}", property && "property #{property.inspect}"].compact.join(" for ")
      end
    end

    # options is mutable.
    def call(input, options)
      trace = options[:pipeline_trace] || (options[:options] && options[:options][:pipeline_trace])

      inject(input) do |memo, block|
        res = evaluate(block, memo, options)
        trace << trace_entry(block, options) if trace
        return(Stop) if Stop == res

        res
      end
    end

    def step_names
      map { |step| Pipeline.step_name(step) || step.inspect }
    end
    alias_method :names, :step_names
    alias_method :order, :step_names

  private
    def evaluate(block, input, options)
      block.call(input, options)
    end

    def trace_entry(block, options)
      name = Pipeline.step_name(block) || block.inspect
      property = options[:binding] && options[:binding].name

      [property, name]
    end


    module Macros # TODO: explicit test.
      # Macro to quickly modify an array of functions via Pipeline::Insert and return a
      # Pipeline instance.
      def insert(functions, new_function, options)
        Pipeline.new(Pipeline::Insert.(functions, new_function, options))
      end
    end
    extend Macros
  end # Pipeline


  # Collect applies a pipeline to each element of input.
  class Collect < Pipeline
    # when stop, the element is skipped. (should that be Skip then?)
    def call(input, options)
      arr = []
      input.each_with_index do |item_fragment, i|
        result = super(item_fragment, options.merge(index: i)) # DISCUSS: NO :fragment set.
        Pipeline::Stop == result ? next : arr << result
      end
      arr
    end

    class Hash < Pipeline
      def call(input, options)
        {}.tap do |hsh|
          input.each { |key, item_fragment|
            hsh[key] = super(item_fragment, options) }# DISCUSS: NO :fragment set.
        end
      end
    end
  end
end
