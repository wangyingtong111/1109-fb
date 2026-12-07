# frozen_string_literal: true
require_relative '../class_loader'
require_relative '../scalar_scanner'

module Psych
  module Nodes
    ###
    # The base class for any Node in a YAML parse tree.  This class should
    # never be instantiated.
    class Node
      include Enumerable

      # The children of this node
      attr_reader :children

      # An associated tag
      attr_reader :tag

      # The line number where this node start
      attr_accessor :start_line

      # The column number where this node start
      attr_accessor :start_column

      # The line number where this node ends
      attr_accessor :end_line

      # The column number where this node ends
      attr_accessor :end_column

      # The original source text this node was parsed from, when available.
      # It is attached by Psych.parse and Psych.parse_stream so selected
      # nodes can later be rendered without re-emitting the whole document.
      attr_accessor :source
      alias original_source source
      alias original_source= source=

      # Create a new Psych::Nodes::Node
      def initialize
        @children = []
      end

      ###
      # Iterate over each node in the tree. Yields each node to +block+ depth
      # first.
      def each &block
        return enum_for :each unless block_given?
        Visitors::DepthFirst.new(block).accept self
      end

      ###
      # Convert this node to Ruby.
      #
      # See also Psych::Visitors::ToRuby
      def to_ruby(symbolize_names: false, freeze: false, strict_integer: false, parse_symbols: true)
        Visitors::ToRuby.create(symbolize_names: symbolize_names, freeze: freeze, strict_integer: strict_integer, parse_symbols: parse_symbols).accept(self)
      end
      alias :transform :to_ruby

      ###
      # Convert this node to YAML.
      #
      # Pass <tt>source:</tt> (or <tt>preserve: true</tt> for a parsed node) to
      # replace only source ranges whose values differ from the original input.
      # Without that option the complete node is emitted as before.
      #
      # See also Psych::Visitors::Emitter
      def yaml io = nil, options = {}, **keywords
        if io.is_a?(Hash)
          options = io.merge(options).merge(keywords)
          io = nil
        elsif !keywords.empty?
          options = options.merge(keywords)
        end
        if String === io
          options = { :source => io }.merge(options)
          io = nil
        end

        preserve_keys = [:preserve, :preserve_original, :preserve_format,
                         :source, :original, :original_source,
                         :original_yaml, :preserve_source, :yaml_source,
                         :source_text]
        preserve_requested = preserve_keys.any? do |key|
          options.key?(key) && options[key] != false && !options[key].nil?
        end

        if preserve_requested
          source = preserve_keys.map { |key| options[key] }.find { |value| String === value }
          source ||= self.source
          unless source
            raise ArgumentError, "source is not available for this node"
          end
          result = Psych::Editor.render(self, source)
          return result unless io
          io.write(result)
          return io
        end

        require "stringio" unless defined?(StringIO)

        real_io = io || StringIO.new(''.encode('utf-8'))

        Visitors::Emitter.new(real_io, options).accept self
        return real_io.string unless io
        io
      end
      alias :to_yaml :yaml

      def alias?;    false; end
      def document?; false; end
      def mapping?;  false; end
      def scalar?;   false; end
      def sequence?; false; end
      def stream?;   false; end
    end
  end
end
