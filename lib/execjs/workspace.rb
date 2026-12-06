require "execjs/module"

module ExecJS
  # A Workspace describes how a build directory wants external runtimes to be
  # discovered without touching the process +PATH+ or any other global state.
  #
  # +paths+ are searched first (local-first candidates) before falling back to
  # the process +PATH+. +extensions+ is the caller supplied convention for
  # executable suffixes (e.g. <tt>[".exe", ".cmd"]</tt> on Windows); when empty
  # the platform default discovery rules are used.
  class Workspace
    # Directories searched before the process +PATH+.
    attr_reader :paths

    # Caller supplied executable suffix convention.
    attr_reader :extensions

    def initialize(paths: [], extensions: [])
      @paths      = Array(paths).dup.freeze
      @extensions = normalize_extensions(extensions).freeze
    end

    # Convenience constructor accepting a Workspace or a plain options hash.
    def self.from(options)
      return nil if options.nil?
      return options if options.is_a?(Workspace)
      new(paths: options[:paths], extensions: options[:extensions])
    end

    # Builds the ordered list of concrete candidate locations for +command+.
    # Workspace directories are emitted first, then the process +PATH+, so the
    # array itself documents the effective search priority.
    def candidates(command)
      program, arguments = command.to_s.split(/\s+/, 2)
      names = expanded_names(program)
      search_paths.flat_map do |dir|
        names.map do |name|
          full_path = File.expand_path(name, dir)
          arguments ? "#{full_path} #{arguments}" : full_path
        end
      end
    end

    # Resolves +command+ using this workspace's search settings. Returns the
    # first executable, regular file found, or +nil+ when nothing matches.
    def locate(command)
      candidates(command).find { |candidate| executable_file?(program_path(candidate)) }
    end

    def executable_file?(path)
      File.executable?(path) && File.file?(path)
    end

    # Extracts the executable path from a candidate that may carry arguments.
    def program_path(candidate)
      candidate.to_s.split(/\s+/, 2).first
    end

    private
      def normalize_extensions(extensions)
        Array(extensions).map do |extension|
          extension = extension.to_s
          extension = extension.sub(/\A\.+/, "")
          extension.empty? ? extension : ".#{extension}"
        end.reject(&:empty?)
      end

      def expanded_names(program)
        if extensions.empty?
          default_names(program)
        else
          custom_names(program)
        end.uniq
      end

      def default_names(name)
        names = [name]
        if ExecJS.windows? && File.extname(name).empty?
          ENV["PATHEXT"].to_s.split(File::PATH_SEPARATOR).each do |extension|
            names << "#{name}#{extension}"
          end
        end
        names
      end

      def custom_names(name)
        return [name] unless File.extname(name).empty?
        [name] + extensions.map { |extension| "#{name}#{extension}" }
      end

      def search_paths
        @paths + ENV["PATH"].to_s.split(File::PATH_SEPARATOR).reject(&:empty?)
      end
  end
end
