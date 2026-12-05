# frozen_string_literal: true
module YARD
  module Tags
    # A single step in the provenance chain of an inherited parameter
    # description. Each hop records the method being delegated to and the
    # parameter name used on that method, including any explicit renames.
    #
    # @!attribute method_path
    #   @return [String] the path of the method referenced by this hop
    # @!attribute parameter_name
    #   @return [String] the parameter name as it appears on the referenced
    #     method
    # @!attribute local_name
    #   @return [String] the parameter name used on the method that owns the
    #     reference leading to this hop
    ParameterOrigin = Struct.new(:method_path, :parameter_name, :local_name) do
      # @return [String] a human readable description of the mapping performed
      #   by this hop, including the rename when the names differ
      def to_s
        if parameter_name.to_s == local_name.to_s
          "#{method_path}##{parameter_name}"
        else
          "#{method_path}##{parameter_name} (as #{local_name})"
        end
      end
    end

    # A locatable problem discovered while resolving a single parameter's
    # documentation. Diagnostics are attached only to the parameter that could
    # not be resolved so that the remaining parameters stay deliverable.
    #
    # @!attribute code
    #   @return [Symbol] one of +:target_not_found+, +:parameter_not_found+,
    #     +:kind_mismatch+ or +:circular_reference+
    # @!attribute message
    #   @return [String] a human readable description of the problem
    # @!attribute parameter_name
    #   @return [String] the local parameter name the diagnostic applies to
    # @!attribute origins
    #   @return [Array<ParameterOrigin>] the chain walked before the problem
    #     was detected
    ParameterDiagnostic = Struct.new(:code, :message, :parameter_name, :origins)

    # The resolved documentation for one parameter of a queried method.
    #
    # @!attribute name
    #   @return [String] the parameter name exactly as declared in the method
    #     signature (including sigils such as +*+, +&+ or a trailing +:+)
    # @!attribute base_name
    #   @return [String] the parameter name with sigils and keyword markers
    #     stripped, used to match +@param+ tag names
    # @!attribute kind
    #   @return [Symbol] the parameter kind (+:required+, +:optional+,
    #     +:keyword+, +:optional_keyword+, +:splat+, +:double_splat+,
    #     +:block+ or +:other+)
    # @!attribute types
    #   @return [Array<String>, nil] the declared types of the resolved tag
    # @!attribute text
    #   @return [String, nil] the effective description text
    # @!attribute source
    #   @return [Symbol] +:local+ when written on the current method,
    #     +:inherited+ when resolved through references, or +:none+
    # @!attribute origins
    #   @return [Array<ParameterOrigin>] the full reference chain, empty for a
    #     locally documented parameter
    # @!attribute diagnostic
    #   @return [ParameterDiagnostic, nil] the problem attached to this
    #     parameter, if any
    EffectiveParameter = Struct.new(
      :name, :base_name, :kind, :types, :text, :source, :origins, :diagnostic
    ) do
      # @return [Boolean] whether the description was written directly on the
      #   queried method
      def local?
        source == :local
      end

      # @return [Boolean] whether the description was inherited from another
      #   method through a reference chain
      def inherited?
        source == :inherited
      end
    end

    # Queries the effective parameter documentation of a method. Local
    # +@param+ tags always take precedence; parameters without a local tag are
    # resolved, hop by hop, through +(see ...)+ parameter references. Every
    # inherited description carries its full provenance chain, including
    # explicit renames.
    #
    # The query is read-only: it never writes resolved mappings or cycle
    # diagnostics back into the shared {Docstring} or tag objects.
    #
    # @example Renaming and multi-hop inheritance
    #   # @param renamed (see Other#base upstream_name)
    #   def final(renamed); end
    #
    #   docs = EffectiveParameterDocumentation.query(method_object)
    #   docs.first.text    # => description from Other#base#upstream_name
    #   docs.first.origins # => chain describing each delegation
    class EffectiveParameterDocumentation
      # @param [CodeObjects::MethodObject] object the method to query
      # @return [Array<EffectiveParameter>] one entry per parameter declared in
      #   the method's signature, in signature order
      def self.query(object)
        new(object).query
      end

      # @param [CodeObjects::MethodObject] object the method to query
      def initialize(object)
        @object = object
      end

      # @return [Array<EffectiveParameter>] the effective parameter docs
      def query
        return [] unless @object.is_a?(CodeObjects::MethodObject)

        @object.parameters.map do |(raw_name, default)|
          name = raw_name.to_s
          build_parameter(name, default)
        end
      end

      private

      def build_parameter(name, default)
        base = base_name(name)
        kind = parameter_kind(name, default)
        local_tag = find_local_tag(@object, base)

        if local_tag
          effective(name, base, kind, local_tag, :local, [], nil)
        else
          resolve_inherited(name, base, kind)
        end
      end

      def resolve_inherited(name, base, kind)
        ref = find_reference(@object, base)
        return effective(name, base, kind, nil, :none, [], nil) unless ref

        origins = []
        visited = []
        current_object = @object
        current_name = base

        loop do
          key = [current_object.path, current_name.to_s]
          if visited.include?(key)
            return effective(
              name, base, kind, nil, :none, origins,
              cycle_diagnostic(base, current_object, current_name, origins)
            )
          end
          visited << key

          target = resolve_target(ref)
          unless target
            return effective(
              name, base, kind, nil, :none, origins,
              diagnostic(:target_not_found, name, ref, origins)
            )
          end

          source_name = (ref.source_name || ref.name || current_name).to_s
          origins << ParameterOrigin.new(target.path, source_name, current_name)

          target_base = base_name(source_name)
          target_kind = kind_of(target, source_name)
          unless target_kind
            return effective(
              name, base, kind, nil, :none, origins,
              diagnostic(:parameter_not_found, name, ref, origins, target, source_name)
            )
          end

          if target_kind != kind
            return effective(
              name, base, kind, nil, :none, origins,
              diagnostic(:kind_mismatch, name, ref, origins, target, source_name,
                           kind, target_kind)
            )
          end

          target_local = find_local_tag(target, target_base)
          unless target_local
            next_ref = find_reference(target, target_base)
            unless next_ref
              return effective(
                name, base, kind, nil, :none, origins,
                diagnostic(:parameter_not_found, name, ref, origins, target, source_name)
              )
            end
          end

          if target_local
            return effective(name, base, kind, target_local, :inherited, origins, nil)
          end

          next_ref = find_reference(target, target_base)
          current_object = target
          current_name = target_base
          ref = next_ref
        end
      end

      def resolve_target(ref)
        owner = ref.owner
        target =
          if owner.is_a?(CodeObjects::Proxy)
            Registry.at(owner.path)
          else
            owner
          end
        return nil unless target.is_a?(CodeObjects::MethodObject)
        target
      end

      def find_local_tag(object, name = nil)
        tags = object.docstring.direct_tags(:param)
        tags = tags.select { |tag| base_name(tag.name.to_s) == name.to_s } if name
        tags.first
      end

      def find_reference(object, name = nil)
        refs = object.docstring.ref_tags.select { |r| r.tag_name.to_s == 'param' }
        refs = refs.select { |r| base_name(r.name.to_s) == name.to_s } if name
        refs.first
      end

      def kind_of(object, name)
        raw = object.parameters.find do |param, _|
          base_name(param.to_s) == base_name(name.to_s)
        end
        return nil unless raw
        parameter_kind(raw.first.to_s, raw.last)
      end

      def effective(name, base, kind, tag, source, origins, diagnostic)
        EffectiveParameter.new(
          name,
          base,
          kind,
          tag && tag.types,
          tag && tag.text,
          source,
          origins,
          diagnostic
        )
      end

      def diagnostic(code, name, ref, origins, target = nil, source_name = nil,
                      kind = nil, target_kind = nil)
        message =
          case code
          when :target_not_found
            "referenced method `#{ref.owner.path}' could not be found " \
            "for parameter `#{name}'"
          when :parameter_not_found
            "method `#{target.path}' has no parameter `#{source_name}' " \
            "referenced by `#{name}'"
          when :kind_mismatch
            "cannot map `#{name}' (#{kind}) to " \
            "`#{target.path}##{source_name}' (#{target_kind})"
          end
        ParameterDiagnostic.new(code, message, name, origins.dup)
      end

      def cycle_diagnostic(name, object, param_name, origins)
        ParameterDiagnostic.new(
          :circular_reference,
          "circular parameter reference detected for `#{name}' " \
          "while resolving `#{object.path}##{param_name}'",
          name,
          origins.dup
        )
      end

      def base_name(name)
        name.to_s.sub(/\A[*&]+/, '').sub(/:\z/, '').sub(/\A:/, '')
      end

      def parameter_kind(name, default)
        stripped = name.to_s
        return :block if stripped.start_with?('&')
        return :double_splat if stripped.start_with?('**')
        return :splat if stripped.start_with?('*')
        if stripped.end_with?(':')
          return default.nil? ? :keyword : :optional_keyword
        end
        default.nil? ? :required : :optional
      end
    end
  end
end
