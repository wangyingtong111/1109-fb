# frozen_string_literal: true
module YARD
  module Tags
    class RefTagList
      # @return [CodeObjects::Base, CodeObjects::Proxy] the object whose tags
      #   are referenced
      attr_accessor :owner

      # @return [String] the name of the tag to reference (for example, +param+)
      attr_accessor :tag_name

      # @return [String, nil] the name under which the referenced tag is stored
      #   on the current object. When {#source_name} differs from this value the
      #   reference performs an explicit rename of the upstream parameter.
      attr_accessor :name

      # @return [String, nil] the name of the tag (parameter) on the upstream
      #   {#owner} object. Defaults to {#name} when no explicit upstream name is
      #   given, preserving the original reference behaviour.
      attr_accessor :source_name

      # @param [#to_s] tag_name the tag name to look up on the owner
      # @param [CodeObjects::Base, CodeObjects::Proxy, String, Symbol] owner the
      #   object (or path to the object) that owns the referenced tags
      # @param [String, nil] name the local tag name. For a +param+ reference
      #   this is the parameter name as it appears on the current method.
      # @param [String, nil] source_name the parameter name on the upstream
      #   object. Defaults to +name+ so that references keep their original
      #   meaning when no rename is required.
      def initialize(tag_name, owner, name = nil, source_name = nil)
        @owner = CodeObjects::Proxy === owner ? owner : P(owner)
        @tag_name = tag_name.to_s
        @name = name
        @source_name = source_name || name
      end

      def tags
        if owner.is_a?(CodeObjects::Base)
          o = owner.tags(tag_name)
          o = o.select {|t| t.name.to_s == source_name.to_s } if source_name
          o.each do |t|
            t.extend(RefTag)
            t.owner = owner
          end
          o
        else
          []
        end
      end
    end
  end
end
