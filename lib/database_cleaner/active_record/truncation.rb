require "delegate"
require 'database_cleaner/active_record/base'

module DatabaseCleaner
  module ActiveRecord
    class Truncation < Base
      # Raised when a previously built plan no longer describes the objects
      # that are reachable through the strategy's current connection.
      class StalePlanError < StandardError; end

      PlanMismatchError = StalePlanError
      StalePreviewError = StalePlanError
      ObsoletePlanError = StalePlanError

      # A plan is a point-in-time, read-only description of the work a
      # truncation strategy would perform. It intentionally does not feed
      # discovered table names back into the strategy's configuration.
      class Plan
        include Enumerable

        MismatchError = StalePlanError

        attr_reader :strategy, :explicit_only, :explicit_except,
                    :candidate_tables, :discovered_tables,
                    :view_tables, :views,
                    :migration_tables, :migration_storage_names,
                    :excluded_tables, :tables,
                    :connection, :database, :schema, :snapshot,
                    :pre_count, :truncate_option

        def initialize(strategy:, explicit_only:, explicit_except:,
                       candidate_tables:, view_tables:, migration_tables:,
                       migration_storage_names:, excluded_tables:, tables:,
                       connection:, database:, schema:, snapshot:,
                       pre_count:, truncate_option:)
          @strategy = strategy
          @explicit_only = explicit_only.dup.freeze
          @explicit_except = explicit_except.dup.freeze
          @candidate_tables = candidate_tables.dup.freeze
          @discovered_tables = @candidate_tables
          @view_tables = view_tables.dup.freeze
          @views = @view_tables
          @migration_tables = migration_tables.dup.freeze
          @migration_storage_names = migration_storage_names.dup.freeze
          @excluded_tables = excluded_tables.dup.freeze
          @tables = tables.dup.freeze
          @connection = connection
          @database = database
          @schema = schema
          @snapshot = snapshot
          @pre_count = pre_count
          @truncate_option = truncate_option
        end

        alias only explicit_only
        alias except explicit_except
        alias candidates candidate_tables
        alias discovered candidate_tables
        alias migrations migration_tables
        alias tables_to_clean tables
        alias to_clean tables

        def pre_count?
          @pre_count == true
        end

        def exclusions
          {
            explicit: @explicit_except,
            views: @view_tables,
            migrations: @migration_storage_names
          }
        end

        def to_h
          {
            only: @explicit_only,
            explicit_only: @explicit_only,
            except: @explicit_except,
            explicit_except: @explicit_except,
            candidates: @candidate_tables,
            candidate_tables: @candidate_tables,
            discovered_tables: @candidate_tables,
            views: @view_tables,
            view_tables: @view_tables,
            migration_tables: @migration_tables,
            migrations: @migration_tables,
            migration_storage_names: @migration_storage_names,
            excluded_tables: @excluded_tables,
            tables: @tables,
            tables_to_clean: @tables,
            pre_count: @pre_count,
            truncate_option: @truncate_option,
            connection: @connection,
            database: @database,
            schema: @schema
          }
        end

        def each(&block)
          @tables.each(&block)
        end

        def to_a
          @tables.dup
        end

        def to_ary
          to_a
        end

        def size
          @tables.size
        end

        def empty?
          @tables.empty?
        end

        def first
          @tables.first
        end

        def last
          @tables.last
        end

        def include?(table)
          @tables.include?(table)
        end

        def [](key)
          to_h[key.to_sym]
        end

        def key?(key)
          to_h.key?(key.to_sym)
        end

        def keys
          to_h.keys
        end

        def fetch(key, *args, &block)
          to_h.fetch(key.to_sym, *args, &block)
        end

        def ==(other)
          if other.is_a?(Plan)
            @tables == other.tables &&
              @explicit_only == other.explicit_only &&
              @explicit_except == other.explicit_except &&
              @snapshot == other.snapshot
          elsif other.is_a?(Array) || other.respond_to?(:to_ary)
            @tables == other.to_ary
          else
            super
          end
        end

        def stale?(current_snapshot = nil)
          current_snapshot ||= @strategy.send(:plan_snapshot, @strategy.send(:connection))
          @snapshot != current_snapshot
        end

        def clean(*args)
          @strategy.clean(self, *args)
        end

        alias execute clean
        alias apply clean
        alias truncate clean

        def inspect
          "#<#{self.class.name} tables=#{@tables.inspect} " \
            "only=#{@explicit_only.inspect} except=#{@explicit_except.inspect} " \
            "database=#{@database.inspect} schema=#{@schema.inspect} " \
            "pre_count=#{pre_count?}>"
        end
      end

      def initialize(opts={})
        if !opts.empty? && !(opts.keys - [:only, :except, :pre_count, :cache_tables, :reset_ids, :truncate_option]).empty?
          raise ArgumentError, "The only valid options are :only, :except, :pre_count, :reset_ids, :cache_tables and :truncate_option. You specified #{opts.keys.join(',')}."
        end

        @only = Array(opts[:only]).dup
        @except = Array(opts[:except]).dup

        @reset_ids = opts[:reset_ids]
        @pre_count = opts[:pre_count]
        @truncate_option = opts[:truncate_option] || :restrict
        @cache_tables = opts.has_key?(:cache_tables) ? !!opts[:cache_tables] : true
      end

      def db=(value)
        super
        reset_connection
      end

      # Build a read-only snapshot of the cleanup that would happen now.
      def plan(connection_arg = nil, **options)
        active_connection = connection_arg || options[:connection] || connection
        details = inspect_connection(active_connection)

        Plan.new(
          strategy: self,
          explicit_only: @only,
          explicit_except: @except,
          candidate_tables: details[:candidates],
          view_tables: details[:views],
          migration_tables: details[:migration_tables],
          migration_storage_names: details[:migration_storage_names],
          excluded_tables: details[:excluded_tables],
          tables: details[:tables],
          connection: details[:connection],
          database: details[:database],
          schema: details[:schema],
          snapshot: details[:snapshot],
          pre_count: pre_count?,
          truncate_option: @truncate_option
        )
      end

      alias preview plan
      alias cleaning_plan plan
      alias inspect_plan plan
      alias plan_tables plan

      # A no-argument call returns a plan. Supplying a plan applies it.
      def clean_plan(plan_arg = nil, **options)
        if plan_arg.is_a?(Plan)
          clean(plan_arg, **options)
        else
          plan(plan_arg, **options)
        end
      end

      # Clean with an explicitly supplied plan. Before any table is touched,
      # the plan's database/schema identity and object signatures are checked
      # against the current connection.
      def clean(plan_arg = nil, **options)
        plan_arg ||= options[:plan] || options[:preview]
        plan_arg ||= plan

        unless plan_arg.is_a?(Plan)
          raise ArgumentError, "Expected a truncation plan, got #{plan_arg.class}."
        end

        active_connection = connection
        active_connection.disable_referential_integrity do
          validate_plan!(plan_arg, active_connection)

          if plan_arg.pre_count? && active_connection.respond_to?(:pre_count_truncate_tables)
            active_connection.pre_count_truncate_tables(plan_arg.tables, { truncate_option: @truncate_option })
          else
            active_connection.truncate_tables(plan_arg.tables, { truncate_option: @truncate_option })
          end
        end

        connection_class.connection_pool.release_connection
      end

      alias execute clean
      alias clean_with_plan clean
      alias apply_plan clean
      alias clean_with clean

      # Compatibility entry point for callers that only need the final table
      # list. The plan object is the preferred, inspectable interface.
      def tables_to_clean(active_connection = nil)
        plan(active_connection).tables
      end

      def migration_storage_names(active_connection = nil)
        if active_connection && active_connection.respond_to?(:database_cleaner_migration_storage_names)
          return active_connection.database_cleaner_migration_storage_names
        end

        names = []
        names << DatabaseCleaner::ActiveRecord::Base.migration_table_name rescue nil
        names << ::ActiveRecord::Base.internal_metadata_table_name rescue nil
        names.compact.uniq
      end

      private

      def reset_connection
        @connection = nil
        @connection_class = nil
        @connection_pool_id = nil
      end

      def connection
        current_pool = begin
          connection_class.connection_pool
        rescue StandardError
          nil
        end

        if @connection && current_pool && @connection_pool_id != current_pool.object_id
          @connection = nil
        end

        @connection ||= begin
          raw_connection = if ::ActiveRecord.version >= Gem::Version.new("7.2")
            connection_class.lease_connection
          else
            connection_class.connection
          end
          @connection_pool_id = current_pool && current_pool.object_id
          ConnectionWrapper.new(raw_connection)
        end
      end

      def inspect_connection(active_connection)
        candidates = table_candidates(active_connection)
        views = view_candidates(active_connection)
        migration_names = migration_storage_names(active_connection)
        if migration_names.empty?
          migration_names = migration_storage_names
        end
        migration_tables = candidates & migration_names

        selected = @only.any? ? @only.dup : candidates.map { |table| table.split(".").last }
        excluded = (@except + views + migration_names).uniq
        tables = selected - excluded

        snapshot = plan_snapshot(active_connection)

        {
          candidates: candidates,
          views: views,
          migration_tables: migration_tables,
          migration_storage_names: migration_names,
          excluded_tables: excluded,
          tables: tables,
          connection: snapshot[:connection],
          database: snapshot[:database],
          schema: snapshot[:schema],
          snapshot: snapshot
        }
      end

      def table_candidates(active_connection)
        if cache_tables?
          active_connection.database_cleaner_table_cache
        else
          active_connection.database_tables
        end
      end

      def view_candidates(active_connection)
        if cache_tables?
          active_connection.database_cleaner_view_cache
        else
          active_connection.database_cleaner_views
        end
      end

      def plan_snapshot(active_connection)
        if active_connection.respond_to?(:database_cleaner_snapshot)
          active_connection.database_cleaner_snapshot
        else
          {
            connection: active_connection.object_id,
            database: nil,
            schema: nil,
            object_version: nil,
            objects: []
          }
        end
      end

      def validate_plan!(plan, active_connection = connection)
        current_snapshot = plan_snapshot(active_connection)
        return if plan.snapshot == current_snapshot

        raise StalePlanError,
          "The truncation plan no longer matches the current connection. " \
          "Rebuild the plan with #plan before cleaning. " \
          "Planned database/schema: #{plan.database.inspect}/#{plan.schema.inspect}; " \
          "current database/schema: #{current_snapshot[:database].inspect}/#{current_snapshot[:schema].inspect}."
      end

      def cache_tables?
        !!@cache_tables
      end

      def pre_count?
        @pre_count == true
      end
    end

    class ConnectionWrapper < SimpleDelegator
      def initialize(connection)
        extend AbstractAdapter
        case connection.adapter_name
        when "Mysql2", "Trilogy"
          extend AbstractMysqlAdapter
        when "SQLite"
          extend AbstractMysqlAdapter
          extend SQLiteAdapter
        when "PostgreSQL", "PostGIS"
          extend AbstractMysqlAdapter
          extend PostgreSQLAdapter
        end
        super(connection)
      end

      module AbstractAdapter
        # used to be called views but that can clash with gems like schema_plus
        # this gem is not meant to be exposing such an extra interface any way
        def database_cleaner_view_cache
          @views ||= database_cleaner_views
        end

        def database_cleaner_views
          select_values("select table_name from information_schema.views where table_schema = '#{current_database}'") rescue []
        end

        def database_cleaner_table_cache
          # the adapters don't do caching (#130) but we make the assumption that the list stays the same in tests
          @database_cleaner_tables ||= database_tables
        end

        def database_tables
          tables
        end

        def database_cleaner_snapshot
          {
            connection: database_cleaner_connection_identity,
            database: database_cleaner_database_identity,
            schema: database_cleaner_schema_identity,
            object_version: database_cleaner_object_version,
            objects: database_cleaner_object_fingerprints
          }
        end

        def database_cleaner_connection_identity
          pool = begin
            self.pool.object_id if respond_to?(:pool)
          rescue StandardError
            nil
          end
          [adapter_name, pool, __getobj__.object_id]
        end

        def database_cleaner_database_identity
          database = begin
            pool.db_config.configuration_hash[:database]
          rescue StandardError
            nil
          end
          current_database = begin
            current_database()
          rescue StandardError
            nil
          end
          [adapter_name, database, current_database]
        end

        def database_cleaner_schema_identity
          schema_search_path if respond_to?(:schema_search_path)
        rescue StandardError
          nil
        end

        def database_cleaner_migration_storage_names
          names = []
          begin
            migration_source = if pool.respond_to?(:schema_migration)
              pool.schema_migration
            elsif respond_to?(:schema_migration)
              schema_migration
            end
            names << migration_source.table_name if migration_source
          rescue StandardError
            names << DatabaseCleaner::ActiveRecord::Base.migration_table_name rescue nil
          end

          begin
            internal_source = if pool.respond_to?(:internal_metadata)
              pool.internal_metadata
            elsif respond_to?(:internal_metadata)
              internal_metadata
            end
            names << internal_source.table_name if internal_source
          rescue StandardError
            names << ::ActiveRecord::Base.internal_metadata_table_name rescue nil
          end

          names.compact.uniq
        rescue StandardError
          names.compact.uniq
        end

        def database_cleaner_object_version
          nil
        end

        def database_cleaner_object_fingerprints
          []
        end

        def truncate_table(table_name)
          execute("TRUNCATE TABLE #{quote_table_name(table_name)}")
        rescue ::ActiveRecord::StatementInvalid
          execute("DELETE FROM #{quote_table_name(table_name)}")
        end

        def truncate_tables(tables, opts)
          tables.each { |t| truncate_table(t) }
        end
      end

      module AbstractMysqlAdapter
        def pre_count_truncate_tables(tables, opts = {})
          truncate_tables(pre_count_tables(tables), opts)
        end

        def pre_count_tables(tables)
          tables.select { |table| has_been_used?(table) }
        end

        private

        def row_count(table)
          select_value("SELECT EXISTS (SELECT 1 FROM #{quote_table_name(table)} LIMIT 1)")
        end

        def auto_increment_value(table)
          select_value(<<-SQL).to_i
            SELECT auto_increment
            FROM information_schema.tables
            WHERE table_name = '#{table}'
            AND table_schema = database()
          SQL
        end

        # This method tells us if the given table has been inserted into since its
        # last truncation. Note that the table might have been populated, which
        # increased the auto-increment counter, but then cleaned again such that
        # it appears empty now.
        def has_been_used?(table)
          has_rows?(table) || auto_increment_value(table) > 1
        end

        def has_rows?(table)
          row_count(table) > 0
        end
      end

      module SQLiteAdapter
        def database_cleaner_views
          select_values("SELECT name FROM sqlite_master WHERE type = 'view' ORDER BY name")
        rescue StandardError
          []
        end

        def database_cleaner_database_identity
          select_rows("PRAGMA database_list").map do |row|
            [row[1], row[2]]
          end.sort
        rescue StandardError
          super
        end

        def database_cleaner_schema_identity
          select_rows("PRAGMA database_list").map { |row| row[1] }.sort
        rescue StandardError
          super
        end

        def database_cleaner_object_version
          select_value("PRAGMA schema_version").to_i
        rescue StandardError
          nil
        end

        def database_cleaner_object_fingerprints
          select_rows(<<-SQL).sort
            SELECT type, name, tbl_name, rootpage, sql
            FROM sqlite_master
            WHERE type IN ('table', 'view')
          SQL
        rescue StandardError
          super
        end

        def truncate_table(table_name)
          super
          if uses_sequence?
            execute("DELETE FROM sqlite_sequence where name = '#{table_name}';")
          end
        end

        def truncate_tables(tables, opts)
          tables.each { |t| truncate_table(t) }
        end

        def pre_count_truncate_tables(tables, opts = {})
          truncate_tables(pre_count_tables(tables), opts)
        end

        def pre_count_tables(tables)
          sequences = fetch_sequences
          tables.select { |table| has_been_used?(table, sequences) }
        end

        private

        def fetch_sequences
          return {} unless uses_sequence?
          results = select_all("SELECT * FROM sqlite_sequence")
          Hash[results.rows]
        end

        def has_been_used?(table, sequences)
          count = sequences.fetch(table) { row_count(table) }
          count > 0
        end

        def row_count(table)
          select_value("SELECT EXISTS (SELECT 1 FROM #{quote_table_name(table)} LIMIT 1)")
        end

        # Returns a boolean indicating if the SQLite database is using the sqlite_sequence table.
        def uses_sequence?
          select_value("SELECT name FROM sqlite_master WHERE type='table' AND name='sqlite_sequence';")
        end
      end

      module PostgreSQLAdapter
        def database_tables
          tables_with_schema
        end

        def truncate_tables(table_names, opts)
          return if table_names.nil? || table_names.empty?

          execute("TRUNCATE TABLE #{table_names.map{|name| quote_table_name(name)}.join(', ')} RESTART IDENTITY #{opts[:truncate_option]};")
        end

        def pre_count_truncate_tables(tables, opts = {})
          truncate_tables(pre_count_tables(tables), opts)
        end

        def pre_count_tables(tables)
          tables.select { |table| has_been_used?(table) }
        end

        def database_cleaner_table_cache
          # AR returns a list of tables without schema but then returns a
          # migrations table with the schema. There are other problems, too,
          # with using the base list. If a table exists in multiple schemas
          # within the search path, truncation without the schema name could
          # result in confusing, if not unexpected results.
          @database_cleaner_tables ||= tables_with_schema
        end

        private

        # Returns a boolean indicating if the given table has an auto-inc number higher than 0.
        # Note, this is different than an empty table since an table may populated, the index increased,
        # but then the table is cleaned.  In other words, this function tells us if the given table
        # was ever inserted into.
        def has_been_used?(table)
          return has_rows?(table) unless has_sequence?(table)

          cur_val = select_value("SELECT last_value from #{table}_id_seq;").to_i
          cur_val > 0
        end

        def has_sequence?(table)
          select_value("SELECT true FROM pg_class WHERE relname = '#{table}_id_seq';")
        end

        def has_rows?(table)
          select_value("SELECT true FROM #{table} LIMIT 1;")
        end

        def tables_with_schema
          rows = select_rows <<-_SQL
            SELECT schemaname || '.' || tablename
            FROM pg_tables
            WHERE
              tablename !~ '_prt_' AND
              #{DatabaseCleaner::ActiveRecord::Base.exclusion_condition('tablename')} AND
              schemaname = ANY (current_schemas(false))
          _SQL
          rows.collect { |result| result.first }
        end
      end
    end
    private_constant :ConnectionWrapper
  end
end
