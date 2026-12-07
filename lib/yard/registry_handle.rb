# frozen_string_literal: true
require 'thread'

module YARD
  # Raised when a yardoc index exists on disk but is not in a complete,
  # readable state (for instance, while it is still being written).
  class IncompleteIndexError < IOError; end

  # @private
  # Forwards {#at} to a handle that may not yet exist at store-build time.
  # Lets deserialized {StubProxy} references inside a handle's store resolve
  # through the handle without requiring the handle during construction.
  class HandleRegistry
    def initialize; @handle = nil end

    attr_writer :handle

    def at(path)
      raise IOError, "registry handle is closed" if @handle.nil?

      @handle.at(path)
    end
  end

  # A RegistryHandle is an isolated, read-only view onto a single yardoc
  # index. Every handle owns its own {RegistryStore}, so objects resolved
  # through the handle always come from the index the handle was opened on,
  # even if the process-wide default index is switched to a newer version
  # while the handle is still in use.
  #
  # Handles are the unit of resource ownership for a yardoc index. The store
  # (and its on-disk serializer) backing a given yardoc path is shared and
  # reference counted between all open handles pointing at that path. The
  # underlying resources are only released once every handle for the path has
  # been closed.
  #
  # The ordinary, single-index {Registry} workflow and direct
  # {Registry.load_yardoc} calls are unaffected; handles are an opt-in API for
  # services that need to serve more than one index version concurrently.
  #
  # @example Opening a version-pinned view
  #   handle = RegistryHandle.open('project-1.yardoc')
  #   handle.at('Worker#read').docstring
  #   handle.close
  #
  # @example Block form closes the handle automatically
  #   RegistryHandle.open('project-1.yardoc') do |handle|
  #     handle.resolve(nil, 'Worker#read')
  #   end
  class RegistryHandle
    # Guards all process-wide handle bookkeeping.
    @mutex = Mutex.new
    # Maps a real yardoc path to its shared, reference counted entry.
    @entries = {}
    # The yardoc path currently served to requests that do not pin a version.
    @default_file = nil
    # The last yardoc path that was opened successfully for the default view.
    @last_good_file = nil

    class << self
      # @return [String, nil] the yardoc path that new, unpinned requests open
      attr_reader :default_file

      # Opens a read handle onto the yardoc index at +file+.
      #
      # @param [String] file the yardoc file/directory to read
      # @return [RegistryHandle] the open handle
      # @raise [Errno::ENOENT] if +file+ does not exist
      # @raise [IncompleteIndexError] if +file+ exists but is not complete
      # @see #close
      def open(file)
        handle = new(file)
        if block_given?
          begin
            yield handle
          ensure
            handle.close
          end
        else
          handle
        end
      end

      # Opens a handle for the process-wide {default_file}. If the default
      # index cannot be opened because it is missing or incomplete, the last
      # successfully opened index is used instead so that a partially rebuilt
      # index never takes down the default view.
      #
      # @return [RegistryHandle] a handle onto the default (or last good) index
      # @raise [Errno::ENOENT, IncompleteIndexError] if no readable index is
      #   available
      def open_default
        file = @mutex.synchronize { @default_file || @last_good_file }
        raise Errno::ENOENT, "no default yardoc index configured" if file.nil?

        begin
          handle = open(file)
        rescue Errno::ENOENT, IncompleteIndexError
          fallback = @mutex.synchronize { @last_good_file }
          raise if fallback.nil? || fallback == file

          handle = open(fallback)
        end
        @mutex.synchronize { @last_good_file = handle.file }
        handle
      end

      # Points the default view at a new yardoc index. Already-open handles are
      # unaffected and keep reading their original index; only subsequent
      # {open_default} calls observe the new path. The new path is adopted as
      # the last known good index only after {open_default} opens it
      # successfully; a bad switch therefore leaves the previous default view
      # available through the last-good fallback.
      #
      # @param [String] file the yardoc path to serve by default
      # @return [void]
      def switch_default(file)
        @mutex.synchronize { @default_file = file }
      end

      # @return [String, nil] the most recently opened, readable default index
      def last_good_file
        @mutex.synchronize { @last_good_file }
      end

      # Forgets all process-wide handle bookkeeping. Open handles become
      # invalid. Intended for test isolation.
      #
      # @return [void]
      def reset!
        @mutex.synchronize do
          @entries.clear
          @default_file = nil
          @last_good_file = nil
        end
      end

      # Acquires (creating if needed) the shared entry for +file+, validating
      # that the index is present and complete. The entry's reference count is
      # incremented by one.
      #
      # @param [String] file the yardoc path to acquire
      # @return [Hash] the shared entry
      # @raise [Errno::ENOENT] if +file+ does not exist
      # @raise [IncompleteIndexError] if +file+ exists but is not complete
      # @private
      def acquire(file)
        raise Errno::ENOENT, file unless File.exist?(file)

        # The completion/processing locks only exist for the directory based
        # yardoc format. A plain file uses the legacy Marshal layout, which is
        # written atomically and needs no lock.
        if File.directory?(file)
          serializer = Serializers::YardocSerializer.new(file)
          unless serializer.complete?
            raise IncompleteIndexError, "incomplete yardoc index: #{file}"
          end
        end

        @mutex.synchronize do
          entry = @entries[file]
          if entry.nil?
            provider = HandleRegistry.new
            store = RegistryStore.new
            store.registry = provider
            store.load(file)
            entry = {:store => store, :provider => provider, :references => 0}
            @entries[file] = entry
          end
          entry[:references] += 1
          entry
        end
      end

      # Releases one reference to the entry backing +file+. When the final
      # reference is released the shared store is discarded, freeing every
      # resource used only by that index version.
      #
      # @param [String] file the yardoc path to release
      # @return [void]
      # @private
      def release(file)
        @mutex.synchronize do
          entry = @entries[file]
          next unless entry

          entry[:references] -= 1
          @entries.delete(file) if entry[:references] <= 0
        end
      end
    end

    # @return [String] the yardoc path this handle is pinned to
    attr_reader :file

    # @param [String] file the yardoc index to open
    # @raise [Errno::ENOENT, IncompleteIndexError] if the index is unreadable
    # @see RegistryHandle.open
    def initialize(file)
      raise ArgumentError, "yardoc file cannot be nil" if file.nil?

      @file = file
      @closed = false
      @entry = self.class.send(:acquire, file)
      @entry[:provider].handle = self
      @resolver = RegistryResolver.new(self)
    end

    # @return [RegistryStore] the store backing this handle
    # @raise [IOError] if the handle has been closed
    def store
      raise IOError, "registry handle is closed" if closed?

      @entry[:store]
    end

    # @return [Boolean] whether {#close} has been called
    def closed?
      @closed
    end

    # Releases this handle's reference to its index. The index's resources are
    # freed once no open handles remain. Calling +close+ more than once is a
    # no-op.
    #
    # @return [void]
    def close
      return if closed?

      @closed = true
      @entry[:provider].handle = nil
      self.class.send(:release, @file)
    end

    # (see Registry.at)
    # @return [CodeObjects::Base, nil] the object stored at +path+
    # @raise [IOError] if the handle has been closed
    def at(path)
      path ? store[path] : nil
    end
    alias [] at

    # @return [CodeObjects::RootObject] the root object of this index
    def root
      store[:root]
    end

    # (see Registry.resolve)
    # Resolves names strictly within this handle's index.
    #
    # @return [CodeObjects::Base, CodeObjects::Proxy, nil]
    def resolve(namespace, name, inheritance = false, proxy_fallback = false, type = nil)
      @resolver.lookup_by_path name,
        :namespace => namespace, :inheritance => inheritance,
        :proxy_fallback => proxy_fallback, :type => type
    end

    # Forces every object cached on disk for this index into memory.
    #
    # @return [RegistryHandle] the handle, for chaining
    # @see Registry.load_all
    def load_all
      store.load_all
      self
    end

    # (see Registry.all)
    # @return [Array<CodeObjects::Base>] all objects, optionally filtered by type
    def all(*types)
      if types.empty?
        store.values.select {|obj| obj != root }
      else
        types.flat_map {|type| store.values_for_type(type) }
      end
    end

    # (see Registry.paths)
    # @return [Array<String>] every object path in the index
    def paths(reload = false)
      store.keys(reload).map(&:to_s)
    end

    # Iterates over {#all}.
    # @return [Enumerator]
    def each(&block)
      all.each(&block)
    end
  end
end
