# frozen_string_literal: true

require "dry/types"
require "dry/struct/errors"

module Dry
  class Struct
    # Version-aware selection for struct sums.
    #
    # A bare sum keeps the historical behavior: literal input is converted by
    # the first member that accepts it and matching struct instances pass
    # through untouched. A policy-enabled sum additionally checks the version
    # of an already constructed instance before accepting it.
    module Contract
      CONVERTED = :converted
      REUSED_CURRENT = :reused_current
      REUSED_MEMBER = :reused_member
      UNSIGNED_DRAFT = :unsigned_draft
      VERSION_MISMATCH = :version_mismatch
      COERCION_FAILED = :coercion_failed

      DRAFT_NAME = /draft|unissued|unsigned|pending|staging|preview/i
      LEGACY_NAME = /legacy|deprecated|(?:^|_)v\d+(?:_|$)/i

      module_function

      # Flatten a sum into its struct members in declaration order.
      #
      # @param type [Dry::Struct::Sum, Class, Object]
      # @param result [Array<Class>]
      # @return [Array<Class>]
      def leaves(type, result = [])
        if type.is_a?(Dry::Struct::Sum)
          leaves(type.left, result)
          leaves(type.right, result)
        elsif type.is_a?(::Class) && type <= Dry::Struct
          result << type
        elsif type.respond_to?(:left) && type.respond_to?(:right)
          leaves(type.left, result)
          leaves(type.right, result)
        end

        result
      end

      # @param type [Class, Symbol, String]
      # @return [String]
      def simple_name(type)
        name = type.is_a?(::Module) ? type.name : type.to_s
        name.to_s.split("::").last
      end

      # @param sum [Dry::Struct::Sum]
      # @return [Boolean]
      def policy_enabled?(sum)
        policy = sum.respond_to?(:contract_policy) ? sum.contract_policy : nil
        policy.is_a?(Policy) && policy.explicit? && policy.current_declared?
      end

      # Configure a sum as a delivery contract.
      #
      # @param sum [Dry::Struct::Sum]
      # @param options [Hash] options forwarded to {Dry::Struct::Sum#with_selection}
      # @return [Dry::Struct::Sum]
      def for(sum, **options)
        sum.with_selection(**options)
      end

      # Description of one contract resolution. It records whether a new data
      # transformation actually ran, rather than relying on a hash round trip
      # that would discard the source object and its version.
      class Receipt
        attr_reader :status, :transformed, :source, :action, :message, :member,
                    :actual_type, :current, :path, :reason

        def initialize(status:, transformed:, source:, action:, message:,
                       member: nil, actual_type: nil, current: nil, path: [],
                       reason: nil)
          @status = status
          @transformed = transformed == true
          @source = source
          @action = action
          @message = message
          @member = member
          @actual_type = actual_type
          @current = current
          @path = Array(path).dup.freeze
          @reason = reason
          freeze
        end

        def transformed? = @transformed

        def reused? = @action == :reuse_instance

        def rejected?
          [Contract::UNSIGNED_DRAFT, Contract::VERSION_MISMATCH].include?(@status)
        end

        # @return [Hash]
        def to_h
          {
            status: @status,
            transformed: @transformed,
            source: @source,
            action: @action,
            reason: @reason,
            message: @message,
            member: type_name(@member),
            actual_type: type_name(@actual_type),
            current: type_name(@current),
            path: @path
          }
        end

        private

        def type_name(value)
          return nil if value.nil?

          value.is_a?(::Module) ? value.name : value.to_s
        end
      end

      # Business-level rejection. The real runtime type and source object are
      # retained so an unsigned instance is never represented as an approved
      # current-version instance.
      class BusinessError < Dry::Struct::Error
        attr_reader :code, :reason, :actual_type, :member, :field, :path,
                    :receipt, :input

        def initialize(message, code:, reason: nil, actual_type: nil, member: nil,
                       field: nil, path: [], receipt: nil, input: nil)
          super(message)
          @code = code
          @reason = reason || code
          @actual_type = actual_type
          @member = member
          @field = field
          @path = Array(path).dup.freeze
          @receipt = receipt
          @input = input
        end

        alias_method :type, :actual_type

        def label
          "rejected #{Contract.simple_name(@actual_type || @member || "unknown")}"
        end
      end

      # dry-types compatible results enriched with a receipt and business
      # status.
      module Result
        class Success < Dry::Types::Result::Success
          attr_reader :receipt

          def initialize(input, receipt = nil)
            super(input)
            @receipt = receipt
          end

          alias_method :value, :input

          def status = @receipt&.status
        end

        class Failure < Dry::Types::Result::Failure
          attr_reader :receipt, :code, :reason, :field, :path, :member,
                      :actual_type

          def initialize(input, error, receipt: nil, code: nil, reason: nil,
                         field: nil, path: [], member: nil, actual_type: nil)
            super(input, error)
            @receipt = receipt
            @code = code
            @reason = reason
            @field = field
            @path = Array(path).dup.freeze
            @member = member
            @actual_type = actual_type
          end

          alias_method :value, :input

          def status = @code || @receipt&.status

          def type
            @actual_type ||
              (@error.respond_to?(:actual_type) ? @error.actual_type : nil)
          end

          def business_error
            @error if @error.is_a?(Contract::BusinessError)
          end
        end
      end

      # Immutable selection policy. It stores configuration only, never the
      # decision for a particular input path.
      class Policy
        NOT_SET = Object.new.freeze

        attr_reader :current, :mode, :unsigned, :statuses

        def initialize(current: NOT_SET, version: NOT_SET, mode: NOT_SET,
                       delivery: NOT_SET, selection: NOT_SET, unsigned: nil,
                       statuses: nil)
          @current = current.equal?(NOT_SET) ? version : current
          @unsigned = Array(unsigned).freeze
          @statuses = (statuses || {}).to_h.freeze
          @mode = resolve_mode(mode, delivery, selection, @current)
          freeze
        end

        def explicit? = @mode == :explicit

        def convert? = @mode == :convert

        def current_declared?
          !@current.equal?(NOT_SET) && !@current.nil?
        end

        def merge(**changes)
          self.class.new(current: @current, mode: @mode, unsigned: @unsigned,
                         statuses: @statuses, **changes)
        end

        private

        def resolve_mode(mode, delivery, selection, current)
          values = [mode, delivery, selection]
          return :convert if values.any? { |value| closed_mode?(value) }

          explicit = values.any? { |value| explicit_mode?(value) } ||
                     (!current.equal?(NOT_SET) && !current.nil?)
          explicit ? :explicit : :convert
        end

        def closed_mode?(value)
          value == false || value == :convert || value == :legacy ||
            (value.is_a?(::String) && %w[convert legacy closed off].include?(value))
        end

        def explicit_mode?(value)
          value == true || value == :explicit || value == :delivery ||
            (value.is_a?(::String) && %w[explicit delivery on].include?(value))
        end
      end

      # Value, dry-types result and receipt for one resolution.
      class Resolution
        attr_reader :value, :result, :receipt, :path

        def initialize(value, result, receipt, path)
          @value = value
          @result = result
          @receipt = receipt
          @path = Array(path).dup.freeze
        end

        def success? = @result.success?

        def failure? = !success?

        def error = @result.failure? ? @result.error : nil
      end

      # Stateless resolver for a policy-enabled sum.
      class Resolver
        def initialize(sum)
          @sum = sum
          @policy = sum.contract_policy
        end

        def enabled?
          @policy.is_a?(Policy) && @policy.explicit? && @policy.current_declared?
        end

        # @return [Object]
        def call(input, path: [])
          resolution = resolve(input, path: path)
          return resolution.value if resolution.success?

          error = resolution.error
          raise error if error.is_a?(BusinessError)

          raise BusinessError.new(
            error.to_s,
            code: Contract::COERCION_FAILED,
            reason: :resolution_failed,
            path: path,
            input: input
          )
        end

        # @return [Contract::Result::Success, Contract::Result::Failure]
        def try(input, path: [])
          resolve(input, path: path).result
        end

        # @return [Contract::Resolution]
        def resolve(input, path: [])
          unless enabled?
            source = input.is_a?(Dry::Struct) ? :struct_instance : :hash
            return resolve_members(input, path, source: source)
          end

          if input.is_a?(Dry::Struct)
            resolve_instance(input, path)
          else
            resolve_members(input, path, source: :hash)
          end
        end

        private

        def current_klass
          raw = @policy.current
          return raw if raw.is_a?(::Class) && raw <= Dry::Struct
          return nil if raw.nil? || raw.equal?(Policy::NOT_SET)

          members = Contract.leaves(@sum)
          case raw
          when ::Integer
            members[raw]
          when ::Symbol, ::String
            name = raw.to_s
            members.find do |member|
              Contract.simple_name(member) == name ||
                member.name.to_s.end_with?("::#{name}")
            end
          end
        end

        def resolve_instance(input, path)
          current = current_klass

          if current && input.is_a?(current)
            member = matching_leaf(input) || current
            receipt = Receipt.new(
              status: Contract::REUSED_CURRENT,
              transformed: false,
              source: :struct_instance,
              action: :reuse_instance,
              member: member,
              actual_type: input.class,
              current: current,
              path: path,
              message: "Existing #{input.class.name} is an already constructed current " \
                       "version (#{current.name}); the instance is retained by identity " \
                       "and no new data transformation ran."
            )
            return success(input, receipt, path)
          end

          matched = matching_leaf(input)
          if matched && current
            code, reason = classify(matched)
            return reject_business(input, matched, current, code, reason, path)
          end

          resolve_members(input, path, source: :struct_instance)
        end

        # Preserve the declaration-order rule for literal conversion.
        def resolve_members(input, path, source:)
          last_error = nil

          Contract.leaves(@sum).each do |member|
            result = member.try(input)
            if result.success?
              value = result.input
              receipt = Receipt.new(
                status: Contract::CONVERTED,
                transformed: true,
                source: source,
                action: :convert_member,
                member: member,
                actual_type: value.class,
                current: current_klass,
                path: path,
                message: "Input was converted by member #{member.name} in declaration " \
                         "order; a new data transformation ran."
              )
              return success(value, receipt, path)
            end
            last_error = result.error
          end

          receipt = Receipt.new(
            status: Contract::COERCION_FAILED,
            transformed: true,
            source: source,
            action: :convert_failed,
            path: path,
            reason: :no_member_matched,
            message: "Declaration-order member conversion ran but no member accepted the input."
          )
          error = BusinessError.new(
            last_error&.message || "No union member accepted #{input.inspect}",
            code: Contract::COERCION_FAILED,
            reason: :no_member_matched,
            actual_type: input.class,
            field: path.last,
            path: path,
            receipt: receipt,
            input: input
          )
          failure = Result::Failure.new(
            input,
            error,
            receipt: receipt,
            code: Contract::COERCION_FAILED,
            reason: :no_member_matched,
            field: path.last,
            path: path,
            actual_type: input.class
          )
          Resolution.new(input, failure, receipt, path)
        end

        def reject_business(input, member, current, code, reason, path)
          receipt = Receipt.new(
            status: code,
            transformed: false,
            source: :struct_instance,
            action: :reject_existing_instance,
            member: member,
            actual_type: input.class,
            current: current,
            path: path,
            reason: reason,
            message: "No new data transformation ran for the existing #{input.class.name} " \
                     "instance; explicit delivery rejects it at #{path_label(path)} and " \
                     "keeps its real type instead of rebuilding it as #{current.name}."
          )
          error = BusinessError.new(
            "Explicit delivery contract declares #{current.name} as the working business " \
            "version; constructed #{input.class.name} matches non-current member " \
            "#{member.name} (#{reason}) and must not be reconstructed as #{current.name}.",
            code: code,
            reason: reason,
            actual_type: input.class,
            member: member,
            field: path.last,
            path: path,
            receipt: receipt,
            input: input
          )
          failure = Result::Failure.new(
            input,
            error,
            receipt: receipt,
            code: code,
            reason: reason,
            field: path.last,
            path: path,
            member: member,
            actual_type: input.class
          )
          Resolution.new(input, failure, receipt, path)
        end

        def success(value, receipt, path)
          Resolution.new(value, Result::Success.new(value, receipt), receipt, path)
        end

        def matching_leaf(input)
          Contract.leaves(@sum).find { |member| input.is_a?(member) }
        end

        def classify(member)
          status = @policy.statuses[member] ||
                   @policy.statuses[member.name] ||
                   @policy.statuses[Contract.simple_name(member)]

          if @policy.unsigned.any? { |marker| marker == member || marker.to_s == member.name }
            return [Contract::UNSIGNED_DRAFT, :unsigned_draft]
          end

          case status
          when :unsigned_draft, :draft, :unissued, :pending, "draft"
            [Contract::UNSIGNED_DRAFT, :unsigned_draft]
          when :legacy, :old, "legacy"
            [Contract::VERSION_MISMATCH, :legacy_version]
          else
            classify_name(member)
          end
        end

        def classify_name(member)
          name = Contract.simple_name(member)
          if Contract::DRAFT_NAME.match?(name)
            [Contract::UNSIGNED_DRAFT, :unsigned_draft]
          elsif Contract::LEGACY_NAME.match?(name)
            [Contract::VERSION_MISMATCH, :legacy_version]
          else
            [Contract::VERSION_MISMATCH, :version_mismatch]
          end
        end

        def path_label(path)
          path.empty? ? "the root layer" : "layer #{path.map(&:inspect).join(" > ")}"
        end
      end

      # Read-only result for one layer of an already constructed struct graph.
      class LayerReport
        attr_reader :path, :field, :layer_type, :declared_type, :actual_type,
                    :value, :status, :receipt, :error, :children

        def initialize(path:, field:, layer_type:, declared_type:, value:, status:,
                       receipt: nil, error: nil, children: [])
          @path = Array(path).dup.freeze
          @field = field
          @layer_type = layer_type
          @declared_type = declared_type
          @actual_type = value.class
          @value = value
          @status = status
          @receipt = receipt
          @error = error
          @children = children
        end

        def success? = @error.nil?

        alias_method :ok?, :success?

        def rejected?
          @error.is_a?(BusinessError) || @receipt&.rejected? == true
        end

        def reused?
          @receipt&.reused? == true ||
            @status == Contract::REUSED_CURRENT ||
            @status == Contract::REUSED_MEMBER
        end

        def to_h
          {
            path: @path,
            field: @field,
            actual_type: type_name(@actual_type),
            declared_type: type_name(@declared_type),
            status: @status,
            reused: reused?,
            rejected: rejected?,
            receipt: @receipt&.to_h,
            children: @children.map(&:to_h)
          }
        end

        private

        def type_name(value)
          return nil if value.nil?

          value.is_a?(::Module) ? value.name : value.to_s
        end
      end

      # Walks constructed structs without coercing, hashing or replacing them.
      class Inspector
        def initialize(sum)
          @sum = sum
        end

        # @param root [Dry::Struct]
        # @return [Array<LayerReport>]
        def evaluate(root)
          reports = []
          visit(root, @sum, [], nil, reports)
          reports
        end

        # @param root [Dry::Struct]
        # @param segments [Array<Symbol>]
        # @return [LayerReport]
        def resolve_path(root, segments)
          current = root
          path = []
          layer_type = @sum

          Array(segments).each do |segment|
            unless current.is_a?(Dry::Struct) && current.class.has_attribute?(segment)
              raise ArgumentError,
                    "contract layer path segment #{segment.inspect} is not a declared attribute"
            end

            path << segment
            layer_type = attribute_type(current.class, segment)
            current = current[segment]
          end

          build_report(current, layer_type, path, path.last)
        end

        private

        def visit(value, layer_type, path, field, flat)
          report = build_report(value, layer_type, path, field)
          flat << report

          if value.is_a?(Dry::Struct)
            value.class.attribute_names.each do |name|
              child = value[name]
              child_type = attribute_type(value.class, name)
              child_path = path + [name]

              if child.is_a?(Dry::Struct)
                report.children << visit(child, child_type, child_path, name, flat)
              elsif child.is_a?(Array)
                member_type = array_member_type(child_type)
                child.each_with_index do |element, index|
                  next unless element.is_a?(Dry::Struct)

                  report.children << visit(
                    element,
                    member_type,
                    child_path + [index],
                    name,
                    flat
                  )
                end
              end
            end
          end

          report
        end

        def build_report(value, layer_type, path, field)
          unless value.is_a?(Dry::Struct)
            return LayerReport.new(
              path: path,
              field: field,
              layer_type: layer_type,
              declared_type: layer_type,
              value: value,
              status: :non_struct
            )
          end

          if Contract.policy_enabled?(layer_type)
            resolution = Resolver.new(layer_type).resolve(value, path: path)
            return LayerReport.new(
              path: path,
              field: field,
              layer_type: layer_type,
              declared_type: layer_type.contract_policy.current,
              value: value,
              status: resolution.receipt&.status || resolution.result.status,
              receipt: resolution.receipt,
              error: resolution.error
            )
          end

          if layer_type.is_a?(Dry::Struct::Sum)
            matched = Contract.leaves(layer_type).find { |member| value.is_a?(member) }
            if matched
              receipt = Receipt.new(
                status: Contract::REUSED_MEMBER,
                transformed: false,
                source: :struct_instance,
                action: :reuse_instance,
                member: matched,
                actual_type: value.class,
                path: path,
                message: "Existing #{value.class.name} matches union member " \
                         "#{matched.name}; the instance is passed through by identity " \
                         "and no transformation ran."
              )
              return LayerReport.new(
                path: path,
                field: field,
                layer_type: layer_type,
                declared_type: matched,
                value: value,
                status: Contract::REUSED_MEMBER,
                receipt: receipt
              )
            end
          end

          if layer_type.is_a?(::Class) && layer_type <= Dry::Struct
            if value.is_a?(layer_type)
              receipt = Receipt.new(
                status: Contract::REUSED_CURRENT,
                transformed: false,
                source: :struct_instance,
                action: :reuse_instance,
                member: layer_type,
                actual_type: value.class,
                current: layer_type,
                path: path,
                message: "Existing #{value.class.name} is already an instance of declared " \
                         "layer type #{layer_type.name}; identity retained, no transformation ran."
              )
              return LayerReport.new(
                path: path,
                field: field,
                layer_type: layer_type,
                declared_type: layer_type,
                value: value,
                status: Contract::REUSED_CURRENT,
                receipt: receipt
              )
            end

            error = BusinessError.new(
              "Layer #{path_label(path)} declares #{layer_type.name} but received " \
              "constructed #{value.class.name}; the layer structure does not satisfy " \
              "the explicit selection.",
              code: Contract::VERSION_MISMATCH,
              reason: :layer_type_mismatch,
              actual_type: value.class,
              member: layer_type,
              field: field,
              path: path,
              input: value
            )
            return LayerReport.new(
              path: path,
              field: field,
              layer_type: layer_type,
              declared_type: layer_type,
              value: value,
              status: Contract::VERSION_MISMATCH,
              error: error
            )
          end

          LayerReport.new(
            path: path,
            field: field,
            layer_type: layer_type,
            declared_type: layer_type,
            value: value,
            status: :inspected
          )
        end

        def attribute_type(klass, name)
          key = klass.schema.key(name)
          key.respond_to?(:type) ? key.type : key
        rescue ::KeyError
          nil
        end

        def array_member_type(type)
          return type.member if type.respond_to?(:member)

          type.respond_to?(:type) ? type.type : nil
        end

        def path_label(path)
          path.empty? ? "the root layer" : path.map(&:inspect).join(" > ")
        end
      end
    end
  end
end
