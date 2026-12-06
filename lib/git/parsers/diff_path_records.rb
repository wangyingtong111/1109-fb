# frozen_string_literal: true

require 'git/diff_path_record'
require 'git/escaped_path'

module Git
  module Parsers
    # Parses `git diff --raw` output into paired {Git::DiffPathRecord} objects
    #
    # Raw lines have the format:
    #
    #   :old_mode new_mode old_sha new_sha status\tpath
    #
    # or, for renames and copies with two tab-separated paths:
    #
    #   :old_mode new_mode old_sha new_sha Rxx\told_path\tnew_path
    #
    # Unlike the legacy name-status hash extraction, this parser keeps both
    # path endpoints of a matched rename/copy and represents true additions and
    # deletions with a `nil` absent endpoint. Paths containing spaces are kept
    # intact; Git-quoted paths (for non-ASCII or special bytes) are unescaped.
    #
    # @api private
    #
    module DiffPathRecords
      module_function

      # Parses complete raw diff output
      #
      # @param output [String] raw diff stdout
      #
      # @return [Array<Git::DiffPathRecord>] paired records in Git output order
      #
      def parse(output)
        output.to_s.split("\n").filter_map { |line| parse_line(line) }
      end

      # Parses one raw diff line
      #
      # @param line [String] a raw diff line
      #
      # @return [Git::DiffPathRecord, nil] the record, or `nil` for non-raw lines
      #
      def parse_line(line)
        return unless line.start_with?(':')

        fields = line[1..].split(/\s+/, 5)
        status_and_paths = fields.fetch(4).split("\t")
        build_record(status_and_paths)
      end

      # Builds a record from the tab-separated status and path tokens
      #
      # @param status_and_paths [Array<String>] the fifth raw field split by tabs
      #
      # @return [Git::DiffPathRecord]
      #
      def build_record(status_and_paths)
        status_token = status_and_paths.first
        paths = status_and_paths[1..]
        old_path, new_path = endpoints(status_token[0], paths)

        Git::DiffPathRecord.new(
          old_path: unescape_path(old_path),
          new_path: unescape_path(new_path),
          status: status_token
        )
      end

      # Maps raw path tokens to source and destination endpoints
      #
      # A rename/copy line carries two paths; an addition carries only the new
      # path and a deletion only the old path; any other one-path entry is an
      # in-place change with the same path on both sides.
      #
      # @param status_code [String] the one-letter status code
      #
      # @param paths [Array<String>] tab-separated path tokens
      #
      # @return [Array(String, String, nil)] `[old_path, new_path]`
      #
      def endpoints(status_code, paths)
        if paths.length >= 2
          [paths[0], paths[1]]
        else
          path = paths.first
          return [nil, path] if status_code == 'A'
          return [path, nil] if status_code == 'D'

          [path, path]
        end
      end

      # Unescapes a Git-quoted path, returning `nil` for a missing endpoint
      #
      # @param path [String, nil] the raw path token
      #
      # @return [String, nil] the unescaped path
      #
      def unescape_path(path)
        return nil if path.nil?

        if path.start_with?('"') && path.end_with?('"')
          Git::EscapedPath.new(path[1..-2]).unescape
        else
          path
        end
      end
    end
  end
end
