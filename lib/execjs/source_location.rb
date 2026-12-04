# frozen_string_literal: true

require "json"

module ExecJS
  # A mapped position in one of the source inputs supplied by the caller.
  class SourceLocation
    attr_reader :label, :line, :column, :codepoint_column, :byte_column,
                :encoding, :generated_line, :generated_column, :kind
    attr_accessor :method

    def initialize(label:, line:, column:, codepoint_column: column,
                   byte_column: column, encoding: Encoding::UTF_8.name,
                   generated_line: nil, generated_column: nil,
                   kind: :user, method: nil)
      @label = label
      @line = line
      @column = column
      @codepoint_column = codepoint_column
      @byte_column = byte_column
      @encoding = encoding
      @generated_line = generated_line
      @generated_column = generated_column
      @kind = kind.to_sym
      @method = method
    end

    def user_source?
      kind == :user
    end

    def [](key)
      to_h[key.to_sym]
    end

    def runtime_helper?
      kind == :runtime
    end

    def to_h
      {
        label: label,
        line: line,
        column: column,
        codepoint_column: codepoint_column,
        byte_column: byte_column,
        encoding: encoding,
        generated_line: generated_line,
        generated_column: generated_column,
        kind: kind.to_s,
        method: method
      }
    end

    def to_backtrace_line(frame_method = nil)
      frame_method ||= method
      result = +"#{label}:#{line}:#{column}"
      result << ":in `#{frame_method}'" if frame_method && !frame_method.to_s.empty?
      result << " [ExecJS runtime helper]" if runtime_helper?
      result
    end
  end

  # Maps coordinates from a generated runtime script back to the labelled
  # source segments that were concatenated into it.
  class SourceMap
    Segment = Struct.new(:label, :source, :original_source, :encoding,
                         :start_utf16, :end_utf16, :kind, keyword_init: true)

    EvalFrame = Struct.new(:method, :path, :line, :column,
                           :outer_path, :outer_line, :outer_column,
                           :eval_frame, :raw, keyword_init: true)

    attr_reader :locations, :backtrace_lines, :raw_frames

    def initialize(merged_source, generated_source = merged_source)
      @merged = merged_source.to_s.encode(Encoding::UTF_8)
      @generated = generated_source.to_s.encode(Encoding::UTF_8)
      @segments = []
      @eval_maps = []
      @locations = []
      @backtrace_lines = []
      @raw_frames = []
      @merged_found = @generated.include?(@merged)
      @merged_start_utf16 = locate_merged_start
      @generated_line_starts = build_line_starts(@generated)
    end

    def applicable?
      @merged_found
    end

    def add_segment(label, source, start_offset, original_source: source,
                    encoding: Encoding::UTF_8, kind: :user)
      source = source.to_s.encode(Encoding::UTF_8)
      return self if source.empty?

      start_utf16 = codepoint_offset_to_utf16(@merged, start_offset.to_i)
      segment = Segment.new(
        label: label.to_s,
        source: source,
        original_source: original_source.to_s,
        encoding: encoding || Encoding::UTF_8,
        start_utf16: start_utf16,
        end_utf16: start_utf16 + utf16_length(source),
        kind: kind
      )
      @segments << segment
      self
    end

    # The external adapter evaluates +"(#{source})"+ with JavaScript +eval+.
    # Stack positions in that eval use the parenthesised text, while the
    # stable label belongs to the caller's original +source+.
    def add_eval_input(label, source, encoding: Encoding::UTF_8, kind: :user,
                       original_source: nil)
      source = source.to_s.encode(Encoding::UTF_8)
      return self if source.empty?

      eval_source = "(#{source})"
      eval_map = self.class.new(eval_source, eval_source)
      eval_map.add_segment(
        label, source, 1,
        original_source: original_source || source,
        encoding: encoding,
        kind: kind
      )
      @eval_maps << eval_map
      self
    end

    def rewrite_stack(stack, current_filename = nil)
      current_path = normalize_path(current_filename)
      @current_filename = current_filename
      stack.to_s.split("\n").each do |raw_line|
        next unless raw_line.lstrip.start_with?("at ")

        frame = parse_frame(raw_line)
        @raw_frames << raw_line
        line = rewrite_frame(frame, current_path, raw_line)
        @backtrace_lines << line if line
      end
      self
    end

    def map_generated_coordinate(line, column, path = nil)
      absolute = coordinate_to_utf16_offset(@generated_line_starts, line, column)
      merged_position = absolute - @merged_start_utf16
      segment = find_segment(merged_position)

      if segment
        local_offset = merged_position - segment.start_utf16
        location = map_segment_coordinate(
          segment, local_offset,
          generated_line: line, generated_column: column
        )
        return location
      end

      SourceLocation.new(
        label: "(execjs)", line: line, column: column,
        codepoint_column: column, byte_column: column,
        generated_line: line, generated_column: column,
        kind: :runtime
      )
    end

    def map_anonymous_coordinate(line, column)
      eval_map = @eval_maps.first
      return runtime_location(line, column) unless eval_map

      location = eval_map.map_generated_coordinate(line, column)
      location
    end

    # Maps a compiler diagnostic written to stderr before the runner can
    # catch it. Node reports the file and line on the first line and the
    # column with a caret on the following source excerpt.
    def rewrite_diagnostic(diagnostic, current_filename = nil)
      lines = diagnostic.to_s.split("\n")
      first_line = lines.first.to_s
      match = first_line.match(/\A(?<path>.*):(?<line>\d+)(?::(?<column>\d+))?\z/)
      return nil unless match
      return nil if current_filename && normalize_path(match[:path]) != normalize_path(current_filename)

      line = match[:line].to_i
      column = match[:column]&.to_i
      unless column
        caret_line = lines.find { |candidate| candidate.include?("^") }
        caret_index = caret_line&.index("^")
        column = caret_index + 1 if caret_index
      end
      return nil unless column

      location = map_generated_coordinate(line, column, match[:path])
      return nil unless location.user_source?
      location.method = "SyntaxError"
      @locations << location
      location
    end

    private

    def rewrite_frame(frame, current_path, raw_line)
      if frame.eval_frame
        inner = map_anonymous_coordinate(frame.line, frame.column)
        outer = map_generated_coordinate(
          frame.outer_line, frame.outer_column, frame.outer_path
        ) if frame.outer_line

        @locations << inner if inner.user_source?
        inner.method = frame.method
        line = format_location(inner, frame.method == "eval" ? "eval" : frame.method)
        if outer&.runtime_helper?
          line << " (ExecJS eval wrapper at #{outer.generated_line}:#{outer.generated_column})"
        end
        return line
      end

      if frame.path == "<anonymous>"
        location = map_anonymous_coordinate(frame.line, frame.column)
        @locations << location if location.user_source?
        location.method = frame.method
        return format_location(location, frame.method)
      end

      if current_path && frame.path && normalize_path(frame.path) == current_path
        location = map_generated_coordinate(frame.line, frame.column, frame.path)
        @locations << location if location.user_source?
        location.method = frame.method
        return format_location(location, frame.method)
      end

      line = raw_line.strip.sub(/\Aat\s+/, "")
      if @current_filename
        line = line.gsub(Regexp.escape(@current_filename.to_s), "(execjs)")
        line = line.gsub(Regexp.escape(@current_path), "(execjs)") if @current_path
      end
      line
    end

    def format_location(location, method)
      location.to_backtrace_line(method)
    end

    def parse_frame(line)
      text = line.strip.sub(/\Aat\s+/, "")

      if (match = text.match(/\A(?<method>.+?) \(eval at <anonymous> \((?<outer>.+):(?<outer_line>\d+):(?<outer_column>\d+)\), <anonymous>:(?<line>\d+):(?<column>\d+)\)\z/))
        return EvalFrame.new(
          method: match[:method],
          outer_path: match[:outer],
          outer_line: match[:outer_line].to_i,
          outer_column: match[:outer_column].to_i,
          line: match[:line].to_i,
          column: match[:column].to_i,
          eval_frame: true,
          raw: line
        )
      end

      if (match = text.match(/\A(?<method>.+?) \((?<location>.+)\)\z/))
        location = parse_location(match[:location])
        if location
          return EvalFrame.new(
            method: match[:method], **location, eval_frame: false, raw: line
          )
        end
      end

      location = parse_location(text)
      if location
        return EvalFrame.new(method: nil, **location, eval_frame: false, raw: line)
      end

      EvalFrame.new(method: text, path: nil, line: nil, column: nil,
                    eval_frame: false, raw: line)
    end

    def parse_location(location)
      return nil if location.nil? || location == "<anonymous>"
      match = location.match(/\A(?<path>.*):(?<line>\d+):(?<column>\d+)\z/)
      return nil unless match

      {
        path: match[:path],
        line: match[:line].to_i,
        column: match[:column].to_i
      }
    end

    def map_segment_coordinate(segment, utf16_offset, generated_line:, generated_column:)
      codepoint_offset = codepoint_offset_from_utf16(segment.source, utf16_offset)
      line, codepoint_column = line_and_column(segment.source, codepoint_offset)
      byte_column = encoding_byte_column(segment.original_source, line, codepoint_column, segment.encoding)

      SourceLocation.new(
        label: segment.label,
        line: line,
        column: codepoint_column,
        codepoint_column: codepoint_column,
        byte_column: byte_column,
        encoding: segment.encoding.name,
        generated_line: generated_line,
        generated_column: generated_column,
        kind: segment.kind
      )
    end

    def runtime_location(line, column)
      SourceLocation.new(
        label: "(execjs)", line: line, column: column,
        codepoint_column: column, byte_column: column,
        generated_line: line, generated_column: column,
        kind: :runtime
      )
    end

    def find_segment(position)
      @segments.find { |segment| position >= segment.start_utf16 && position < segment.end_utf16 }
    end

    def locate_merged_start
      char_offset = @generated.index(@merged)
      return 0 unless char_offset
      codepoint_offset_to_utf16(@generated, char_offset)
    end

    def build_line_starts(source)
      starts = [0]
      offset = 0
      source.each_line do |line|
        offset += utf16_length(line)
        starts << offset
      end
      starts
    end

    def coordinate_to_utf16_offset(starts, line, column)
      line_start = starts[line - 1] || 0
      offset = line_start + column.to_i - 1
      line_end = starts[line]
      offset = line_end - 1 if line_end && offset >= line_end
      offset
    end

    def utf16_length(string)
      string.encode(Encoding::UTF_16LE).bytesize / 2
    rescue Encoding::UndefinedConversionError
      string.each_char.sum { |char| char.ord > 0xFFFF ? 2 : 1 }
    end

    def codepoint_offset_to_utf16(string, codepoint_offset)
      offset = 0
      result = 0
      string.each_char do |char|
        break if offset >= codepoint_offset
        result += utf16_length(char)
        offset += 1
      end
      result
    end

    def codepoint_offset_from_utf16(string, utf16_offset)
      codepoint_offset = 0
      utf16_position = 0
      string.each_char do |char|
        break if utf16_position >= utf16_offset
        utf16_position += utf16_length(char)
        codepoint_offset += 1
      end
      codepoint_offset
    end

    def line_and_column(string, codepoint_offset)
      line = 1
      column = 1
      consumed = 0
      string.each_char do |char|
        break if consumed >= codepoint_offset
        if char == "\n"
          line += 1
          column = 1
        else
          column += 1
        end
        consumed += 1
      end
      [line, column]
    end

    def encoding_byte_column(original_source, line, codepoint_column, encoding)
      lines = original_source.to_s.lines
      original_line = lines[line - 1] || +""
      prefix = original_line.chars.first(codepoint_column - 1).join
      prefix.bytesize + 1
    rescue ArgumentError
      codepoint_column
    end

    def normalize_path(path)
      return nil if path.nil?
      path = path.to_s.sub(/\Afile:\/\/\//, "")
      path = path.tr("\\", "/")
      if path =~ /\A[a-zA-Z]:\// || path.start_with?("/")
        path = File.expand_path(path).tr("\\", "/")
      end
      path.downcase
    rescue StandardError
      path.tr("\\", "/").downcase
    end
  end
end
