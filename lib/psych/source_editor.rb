# frozen_string_literal: true

require "stringio"
require_relative "exception"

module Psych
  ###
  # Raised by the bang variants of Psych::Editor methods when an edit cannot
  # be represented safely in the original source.
  class EditError < Psych::Exception
    attr_reader :reason, :node, :path, :file, :line, :column, :offset
    alias line_number line
    alias column_number column
    alias problem reason

    def initialize reason, node: nil, path: nil, file: nil
      @reason = reason
      @node   = node
      @path   = path
      @file   = file

      if node
        @line   = node.start_line ? node.start_line + 1 : nil
        @column = node.start_column ? node.start_column + 1 : nil
        @offset = node.start_column
      end

      location = if @line
        " at line #{@line} column #{@column}"
      else
        ""
      end
      super("#{reason}#{location}")
    end

    def success?
      false
    end

    def [](key)
      public_send(key)
    end

    def to_h
      {
        :reason => reason, :node => node, :path => path, :file => file,
        :line => line, :column => column, :offset => offset
      }
    end
  end

  # A source-preserving YAML editor.
  #
  # Psych normally turns an AST back into YAML by emitting the whole document.
  # That is still the right behavior for object serialization, but it loses
  # comments and the original layout.  Editor keeps the original text and only
  # replaces the source range belonging to the node selected by a structural
  # path.
  #
  #   editor = Psych::Editor.new(File.read("config.yml"))
  #   editor.update(["service", "mode"], "new")
  #   editor.save("config.yml")
  #
  # Paths use mapping keys and sequence indexes.  A dotted String or Symbol is
  # also accepted:
  #
  #   editor.preview("service.mode", "new")
  #
  # Preview does not change the editor's source.  update and set do.
  class Editor
    UNDEFINED = Object.new

    attr_reader :source, :original_source, :filename, :stream

    def initialize source, filename: nil
      @source = read_source(source)
      @original_source = @source
      @filename = filename
      @last_error = nil
      reparse
    end

    def self.parse source, filename: nil
      new(source, filename: filename)
    end

    def self.load source, filename: nil
      new(source, filename: filename)
    end

    def self.load_file path, filename: path
      new(File.read(path), filename: filename)
    end
    class << self
      alias parse_file load_file
    end

    def self.from_file path, filename: path
      load_file(path, filename: filename)
    end

    # Return the parsed stream.  It is rebuilt after each successful edit.
    def root
      @stream
    end

    def documents
      @stream.children
    end

    def document index = 0
      documents.fetch(index)
    end

    # Resolve a structural path without changing source.
    def node_at path, document: nil, **options
      target, = resolve_target(normalize_path(path), document, options)
      @last_error = nil
      target
    rescue EditError => error
      @last_error = error
      error
    end
    alias node node_at
    alias find_node node_at
    alias locate node_at

    # Update one selected value and return the complete new YAML source.
    #
    # An EditError is returned (rather than raised) when the selected node
    # cannot be edited safely.  The error contains the offending node and
    # one-based line and column information.
    def update target = UNDEFINED, value = UNDEFINED, **options
      if target.equal?(UNDEFINED) && options.key?(:path)
        target = options.delete(:path)
      end
      if options.delete(:preview) || options.delete(:dry_run)
        return preview(target, value, options)
      end
      candidate, _node = edit_source(target, value, options)
      @source = candidate
      @bom = nil
      reparse
      @last_error = nil
      @source
    rescue EditError => error
      @last_error = error
      error
    end

    def update! target = UNDEFINED, value = UNDEFINED, **options
      result = update(target, value, options)
      raise result if result.is_a?(EditError)
      result
    end

    # Build the result of an update without storing it.
    def preview target = UNDEFINED, value = UNDEFINED, **options
      if target.equal?(UNDEFINED) && options.key?(:path)
        target = options.delete(:path)
      end
      candidate, _node = edit_source(target, value, options)
      @last_error = nil
      candidate
    rescue EditError => error
      @last_error = error
      error
    end

    def preview! target = UNDEFINED, value = UNDEFINED, **options
      result = preview(target, value, options)
      raise result if result.is_a?(EditError)
      result
    end

    alias set update
    alias set! update!
    alias assign update
    alias replace update
    alias patch update
    alias change update
    alias edit update
    alias apply update
    alias put update
    alias modify update
    alias dry_run preview

    def last_error
      @last_error
    end

    def last_success?
      @last_error.nil?
    end

    # Return the current source.  yaml and to_s are intentionally aliases:
    # the editor is a source writer, not an AST emitter.
    def yaml io = nil, _options = {}
      return @source unless io
      io.write(@source)
      io
    end
    alias to_yaml yaml

    def to_s
      @source
    end

    def to_ruby **options
      document(0).to_ruby(**options)
    end
    alias load to_ruby
    alias object to_ruby

    # Save the source.  With no destination, return it (useful for callers
    # that want to do their own atomic write).
    def save destination = nil
      return @source unless destination

      if destination.respond_to?(:write)
        destination.write(@source)
        destination
      else
        File.write(destination, @source)
        @source
      end
    end
    alias write save

    # Render +node+ into +source+, changing only source ranges whose values
    # differ from the tree parsed from +source+.  This is the implementation
    # behind Node#yaml(source: ...).
    def self.render node, source, filename: nil
      editor = new(source, filename: filename)
      editor.send(:render_node, node)
    end

    private

    def read_source source
      if source.respond_to?(:read)
        source.read
      elsif source.respond_to?(:to_str)
        source.to_str
      else
        raise TypeError, "source must be a String or an IO-like object"
      end
    end

    def reparse
      @parse_source, @bom = split_bom(@source)
      @line_starts = line_starts_for(@parse_source)
      @stream = Psych.parse_stream(@parse_source, filename: @filename)
      @anchor_cache = {}
    end

    def split_bom source
      bom = "\u{FEFF}".encode(source.encoding)
      return [source, ""] unless source.start_with?(bom)
      [source.delete_prefix(bom), bom]
    rescue Encoding::UndefinedConversionError, Encoding::ConverterNotFoundError
      [source, ""]
    end

    def line_starts_for text
      starts = []
      offset = 0
      text.each_line do |line|
        starts << offset
        offset += line.bytesize
      end
      starts << offset
      starts
    end

    def point_to_offset line, column
      unless line && column
        raise EditError.new("node has no source location")
      end
      if line < 0 || line >= @line_starts.length || column < 0
        raise EditError.new("node source location is outside the input")
      end

      line_start = @line_starts[line]
      line_end = line + 1 < @line_starts.length ? @line_starts[line + 1] : @parse_source.bytesize
      return line_start if column == 0 && line + 1 == @line_starts.length

      line_text = @parse_source.byteslice(line_start...line_end)
      prefix = line_text ? line_text[0, column] : nil
      unless prefix && prefix.length == column
        raise EditError.new("node source column #{column + 1} is outside line #{line + 1}")
      end
      line_start + prefix.bytesize
    end

    def node_span node
      [point_to_offset(node.start_line, node.start_column),
       point_to_offset(node.end_line, node.end_column)]
    end

    def scalar_token_span node
      start_offset, end_offset = node_span(node)
      raw = @parse_source.byteslice(start_offset...end_offset)
      prefix_length = scalar_prefix_length(raw)
      [start_offset + prefix_length, end_offset]
    end

    # Node start marks include an anchor or tag.  Keep that prefix verbatim
    # and replace only the scalar token itself.
    def scalar_prefix_length raw
      index = 0
      loop do
        char = raw[index]
        break unless char == "&" || char == "!"

        index += 1
        index += 1 while index < raw.length && raw[index] !~ /[ \t\r\n]/
        index += 1 while index < raw.length && raw[index] =~ /[ \t]/
      end
      raw[0, index].bytesize
    end

    def normalize_path path
      case path
      when Array
        path
      when Integer
        [path]
      when Symbol
        [path]
      when String
        return [] if path.empty?
        path.split(".").map { |part| part.empty? ? part : part }
      else
        raise EditError.new("path must be an Array, String, Symbol, or Integer")
      end
    end

    def resolve_path path, document_index, options
      doc = documents.fetch(Integer(document_index))
      current = doc.root
      traversed_alias = false
      traversed_anchored_definition = nil
      aliases = aliases_for(doc)

      path.each do |segment|
        if current.respond_to?(:anchor) && current.anchor && !current.alias? &&
           aliases.any? { |alias_node| alias_node.anchor == current.anchor }
          traversed_anchored_definition = current
        end
        current = follow_alias(current, doc) { traversed_alias = true }
        case current
        when Nodes::Mapping
          pair = mapping_pair(current, segment)
          current = pair.last
        when Nodes::Sequence
          current = current.children.fetch(Integer(segment))
        else
          raise EditError.new("cannot select #{segment.inspect} below #{current.class.name.split("::").last}",
                              node: current, path: path, file: @filename)
        end
      end

      target = current
      anchor_mode = anchor_mode(options)

      if target.alias?
        case anchor_mode
        when :independent
          return [target, traversed_alias, anchor_mode]
        when :reject
          raise EditError.new("selected position is an alias",
                              node: target, path: path, file: @filename)
        else
          target = follow_alias(target, doc)
        end
      elsif traversed_alias && anchor_mode == :independent
        raise EditError.new(
          "cannot make an independent value below an alias; select the alias itself or edit its definition",
          node: target, path: path, file: @filename
        )
      elsif traversed_anchored_definition && anchor_mode == :independent
        raise EditError.new(
          "an anchor definition used elsewhere is on the selected path; select the alias itself or edit the definition",
          node: traversed_anchored_definition, path: path, file: @filename
        )
      elsif traversed_anchored_definition && anchor_mode == :reject
        raise EditError.new(
          "an anchor definition used elsewhere is on the selected path",
          node: traversed_anchored_definition, path: path, file: @filename
        )
      elsif target.anchor && aliases.any? { |alias_node| alias_node.anchor == target.anchor }
        case anchor_mode
        when :independent
          raise EditError.new(
            "the selected node defines an anchor used elsewhere; select an alias occurrence or edit the definition",
            node: target, path: path, file: @filename
          )
        when :reject
          raise EditError.new(
            "the selected definition is used by an alias",
            node: target, path: path, file: @filename
          )
        end
      end

      [target, traversed_alias, anchor_mode]
    rescue IndexError, KeyError, ArgumentError => error
      raise EditError.new(error.message, path: path, file: @filename)
    end

    def resolve_target path, document_index, options
      explicit_document = !document_index.nil? ||
                          options.key?(:document) || options.key?(:document_index)
      if explicit_document || documents.length <= 1
        index = document_index || options[:document] || options[:document_index] || 0
        return resolve_path(path, index, options)
      end

      first_error = nil
      documents.each_index do |index|
        begin
          return resolve_path(path, index, options)
        rescue EditError => error
          first_error ||= error
        end
      end
      raise first_error
    end

    def mapping_pair mapping, segment
      index = 0
      while index < mapping.children.length
        key = mapping.children[index]
        value = mapping.children[index + 1]
        if key.scalar? && key.value.to_s == segment.to_s
          return [key, value]
        end
        index += 2
      end

      if segment.is_a?(Integer)
        pair_index = segment * 2
        if pair_index >= 0 && pair_index < mapping.children.length
          return [mapping.children[pair_index], mapping.children[pair_index + 1]]
        end
      end

      raise EditError.new("mapping key #{segment.inspect} was not found",
                          node: mapping, path: [segment], file: @filename)
    end

    def follow_alias node, doc
      seen = {}
      while node.alias?
        anchor = node.anchor
        if seen[anchor]
          raise EditError.new("alias cycle through #{anchor.inspect}",
                              node: node, file: @filename)
        end
        seen[anchor] = true
        definition = anchors_for(doc)[anchor]
        unless definition
          raise EditError.new("alias #{anchor.inspect} has no anchor definition",
                              node: node, file: @filename)
        end
        yield if block_given?
        node = definition
      end
      node
    end

    def anchors_for doc
      @anchor_cache[doc.object_id] ||= begin
        anchors = {}
        doc.each do |node|
          if !node.alias? && node.respond_to?(:anchor) && node.anchor
            anchors[node.anchor] = node
          end
        end
        anchors
      end
    end

    def document_for node
      found = documents.find do |doc|
        doc.each.any? { |candidate| candidate.equal?(node) }
      end
      return found if found
      documents.find do |doc|
        doc.start_line == node.start_line && doc.start_column == node.start_column
      end || documents.first
    end

    def aliases_for doc
      doc.each.select(&:alias?)
    end

    def anchor_mode options
      return :independent if options[:independent]
      key = [:anchors, :anchor, :on_anchor, :anchor_mode, :anchor_policy,
             :mode].find { |candidate| options.key?(candidate) }
      value = key ? options[key] : :definition
      return :definition if value == true
      return :independent if value == false

      case value.to_sym
      when :definition, :edit, :edit_definition, :preserve, :references, :reference
        :definition
      when :independent, :value, :copy, :detach, :detached, :detach_value
        :independent
      when :reject, :error, :refuse
        :reject
      else
        raise EditError.new("unknown anchor mode #{value.inspect}")
      end
    end

    def edit_source target, value, options
      if target.is_a?(Hash) && value.equal?(UNDEFINED) && !options.key?(:value)
        target, value = single_change_from_hash(target)
      end
      if value.equal?(UNDEFINED)
        if options.key?(:value)
          value = options[:value]
        else
          raise EditError.new("no replacement value was given")
        end
      end

      document_index = options[:document] || options[:document_index]
      if target.is_a?(Nodes::Node)
        node = target
        path = nil
        mode = anchor_mode(options)
        doc = document_for(node)
        if node.alias? && mode == :independent
          return validate_candidate(replace_alias(node, value, path))
        elsif node.alias? && mode == :reject
          raise EditError.new("selected position is an alias",
                              node: node, path: path, file: @filename)
        elsif node.alias?
          node = follow_alias(node, doc)
        elsif node.respond_to?(:anchor) && node.anchor &&
              aliases_for(doc).any? { |alias_node| alias_node.anchor == node.anchor }
          if mode == :independent
            raise EditError.new(
              "the selected node defines an anchor used elsewhere; select an alias occurrence or edit the definition",
              node: node, path: path, file: @filename
            )
          elsif mode == :reject
            raise EditError.new("the selected definition is used by an alias",
                                node: node, path: path, file: @filename)
          end
        end
      else
        path = normalize_path(target)
        node, _traversed_alias, mode = resolve_target(path, document_index, options)
        if mode == :independent && node.alias?
          return validate_candidate(replace_alias(node, value, path))
        end
      end

      validate_candidate(replace_node(node, value, path))
    end

    def single_change_from_hash change
      if change.length != 1
        raise EditError.new("an update hash must select exactly one value")
      end
      key, value = change.first
      if value.is_a?(Hash) && !value.empty?
        path, leaf = single_change_from_hash(value)
        [normalize_path(key) + path, leaf]
      else
        [normalize_path(key), value]
      end
    end

    def replace_alias node, value, path
      start_offset, end_offset = node_span(node)
      replacement = serialize_plain(value)
      [apply_replacement(start_offset, end_offset, replacement), node]
    end

    def replace_node node, value, path
      unless node.scalar?
        raise EditError.new(
          "only scalar values and alias occurrences can be updated in place",
          node: node, path: path, file: @filename
        )
      end
      if value.is_a?(Hash) || value.is_a?(Array)
        raise EditError.new(
          "a collection cannot be represented as an inline scalar replacement",
          node: node, path: path, file: @filename
        )
      end

      start_offset, end_offset = scalar_token_span(node)
      replacement = serialize_scalar(node, value)
      [apply_replacement(start_offset, end_offset, replacement), node]
    end

    def validate_candidate candidate_node
      candidate, node = candidate_node
      begin
        Psych.parse_stream(candidate, filename: @filename)
      rescue Psych::SyntaxError => error
        raise EditError.new("replacement would produce invalid YAML: #{error.problem}",
                            node: node, file: @filename)
      end
      [candidate, node]
    end

    def apply_replacement start_offset, end_offset, replacement
      before = @parse_source.byteslice(0...start_offset)
      after = @parse_source.byteslice(end_offset..-1)
      @bom + before + replacement + after
    end

    def serialize_plain value
      dumped = Psych.dump(value, nil, line_width: -1)
      root = Psych.parse(dumped).root
      start_offset, end_offset = node_span_in_text(dumped, root)
      dumped.byteslice(start_offset...end_offset)
    end

    def serialize_scalar node, value
      string = value.respond_to?(:to_str) ? value.to_str : nil
      unless string
        return serialize_plain(value)
      end

      case node.style
      when Nodes::Scalar::SINGLE_QUOTED
        emit_scalar(string, Nodes::Scalar::SINGLE_QUOTED)
      when Nodes::Scalar::DOUBLE_QUOTED
        emit_scalar(string, Nodes::Scalar::DOUBLE_QUOTED)
      when Nodes::Scalar::LITERAL
        serialize_block_scalar(node, string, Nodes::Scalar::LITERAL)
      when Nodes::Scalar::FOLDED
        serialize_block_scalar(node, string, Nodes::Scalar::FOLDED)
      else
        if string.include?("\n") || string.include?("\r")
          emit_scalar(string, Nodes::Scalar::DOUBLE_QUOTED)
        else
          serialize_plain(value)
        end
      end
    end

    def emit_scalar value, style
      io = StringIO.new
      emitter = Psych::Emitter.new(io)
      emitter.start_stream(Psych::Parser::UTF8)
      emitter.start_document([], [], true)
      emitter.scalar(value, nil, nil, true, true, style)
      emitter.end_document(true)
      emitter.end_stream
      io.string.sub(/\r?\n\z/, "").gsub(/\r?\n/, source_newline)
    end

    def source_newline
      @source.include?("\r\n") ? "\r\n" : "\n"
    end

    def serialize_block_scalar node, value, style
      start_offset, end_offset = scalar_token_span(node)
      raw = @parse_source.byteslice(start_offset...end_offset)
      first_newline = raw.index("\n")
      return emit_scalar(value, style) unless first_newline

      indicator_line = raw[0..first_newline]
      comment = indicator_line[/\A[|>][0-9+\-]*(?:[ \t]*(#[^\r\n]*)?)[\t ]*(?:\r?\n)?\z/, 1]
      rest = raw[(first_newline + 1)..-1]
      content_indent = if rest && (match = rest.match(/\A( *)/))
        match[1].length
      else
        (node.start_column || 0) + 2
      end

      emitted = emit_scalar(value, style)
      emitted_lines = emitted.split(/\r?\n/, -1)
      indicator = emitted_lines.shift
      newline = source_newline
      content = emitted_lines.map do |line|
        line.empty? ? line : (" " * content_indent) + line.sub(/\A {2}/, "")
      end

      first = indicator
      first += " #{comment}" if comment && !comment.empty?
      ([first] + content).join(newline) + newline
    end

    def node_span_in_text text, node
      starts = line_starts_for(text)
      [offset_in_text(text, starts, node.start_line, node.start_column),
       offset_in_text(text, starts, node.end_line, node.end_column)]
    end

    def offset_in_text text, starts, line, column
      line_start = starts.fetch(line)
      line_end = line + 1 < starts.length ? starts[line + 1] : text.bytesize
      return line_start if column == 0 && line + 1 == starts.length

      line_text = text.byteslice(line_start...line_end)
      prefix = line_text[0, column]
      line_start + (prefix ? prefix.bytesize : 0)
    end

    def render_node current
      if current.scalar? || current.alias?
        return @source unless node_changed?(current)
        if current.scalar?
          start_offset, end_offset = scalar_token_span(current)
          replacement = serialize_scalar_for_current(current)
        else
          start_offset, end_offset = node_span(current)
          replacement = "*#{current.anchor}"
        end
        candidate = apply_replacement(start_offset, end_offset, replacement)
        Psych.parse_stream(candidate, filename: @filename)
        return candidate
      end

      original = find_original_node(current)
      edits = []
      collect_node_edits(original, current, edits)
      return @source if edits.empty?

      candidate = @source
      edits.sort_by { |start_offset, end_offset, _| start_offset }.reverse_each do |start_offset, end_offset, replacement|
        candidate = candidate.byteslice(0...start_offset) + replacement +
                    candidate.byteslice(end_offset..-1)
      end
      Psych.parse_stream(candidate, filename: @filename)
      candidate
    end

    def serialize_scalar_for_current node
      if node.value.respond_to?(:to_str) && node.style == Nodes::Scalar::LITERAL
        serialize_block_scalar(node, node.value.to_str, Nodes::Scalar::LITERAL)
      elsif node.value.respond_to?(:to_str) && node.style == Nodes::Scalar::FOLDED
        serialize_block_scalar(node, node.value.to_str, Nodes::Scalar::FOLDED)
      elsif node.value.respond_to?(:to_str) && node.quoted
        emit_scalar(node.value.to_str, node.style)
      else
        serialize_plain(node.value)
      end
    end

    def node_changed? node
      original = find_original_node(node)
      return true unless original
      original.class != node.class ||
        (original.respond_to?(:value) && original.value != node.value) ||
        (original.respond_to?(:anchor) && original.anchor != node.anchor) ||
        (original.respond_to?(:tag) && original.tag != node.tag)
    end

    def find_original_node node
      if node.stream?
        @stream
      elsif node.document?
        documents.find do |doc|
          same_start = doc.start_line == node.start_line &&
                       doc.start_column == node.start_column
          same_root = doc.root && node.root &&
                      doc.root.class == node.root.class &&
                      doc.root.start_line == node.root.start_line &&
                      doc.root.start_column == node.root.start_column
          same_start || same_root
        end
      else
        find_node_by_position(@stream, node)
      end
    end

    def find_node_by_position tree, node
      if tree.class == node.class &&
         tree.start_line == node.start_line && tree.start_column == node.start_column
        return tree
      end

      (tree.children || []).each do |child|
        found = find_node_by_position(child, node)
        return found if found
      end
      nil
    end

    def collect_node_edits original, current, edits
      unless original && original.class == current.class
        raise EditError.new("the edited tree no longer matches the source structure",
                            node: current, file: @filename)
      end

      if current.scalar?
        if original.value != current.value || original.tag != current.tag
          start_offset, end_offset = scalar_token_span(original)
          edits << [start_offset, end_offset, serialize_scalar_for_current(current)]
        end
      elsif current.alias?
        if original.anchor != current.anchor
          start_offset, end_offset = node_span(original)
          edits << [start_offset, end_offset, "*#{current.anchor}"]
        end
      else
        if original.children.length != current.children.length
          raise EditError.new("adding or removing nodes is not supported by local update",
                              node: current, file: @filename)
        end
        original.children.zip(current.children) do |old_child, new_child|
          collect_node_edits(old_child, new_child, edits)
        end
      end
    end
  end

  # Compatibility names for callers that prefer a more explicit class name.
  DocumentEditor = Editor
  SourceEditor   = Editor
  PreservingEditor = Editor
end
