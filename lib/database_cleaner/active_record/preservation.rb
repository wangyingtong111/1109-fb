module DatabaseCleaner
  module ActiveRecord
    # Builds the referential-preservation plan used by Deletion when the
    # :preserve option is given.
    #
    # Rows in the preserved tables are kept as-is. Every row they reference
    # through real foreign keys (directly or transitively) is kept as well,
    # while unrelated rows in the same tables are still deleted.
    class PreservationPlan
      # Rows in +table+ that must survive cleaning, with the foreign key
      # sources (+referenced_by+) that explain why they are preserved.
      Reference = Struct.new(:table, :column, :values, :referenced_by)

      # A single DELETE statement that Deletion#clean will execute, along
      # with the +kept+ values that the statement spares (empty for full
      # table deletes).
      Statement = Struct.new(:table, :sql, :kept)

      # A reference whose state cannot be guaranteed from the schema or the
      # current data. Reported before anything is executed.
      Issue = Struct.new(:table, :column, :reason)

      attr_reader :references, :statements, :issues

      def self.build(connection, preserve:, clean_tables:)
        new(connection, preserve, clean_tables).tap(&:build)
      end

      def initialize(connection, preserve_tables, clean_tables)
        @connection = connection
        @preserve_tables = preserve_tables
        # Maps unqualified table names to the clean table names as they
        # should appear in DELETE statements (schema-qualified on Postgres).
        @clean_tables = clean_tables.each_with_object({}) do |table, hash|
          hash[table.split(".").last] = table
        end
        @references = []
        @statements = []
        @issues = []
        # table => { column => { value => [source, ...] } }
        @kept = Hash.new { |hash, key| hash[key] = Hash.new { |h, k| h[k] = Hash.new { |hh, kk| hh[kk] = [] } } }
      end

      def build
        scan_preserved_tables
        scan_transitive_references
        build_references
        build_statements
        @issues.uniq!
        self
      end

      private

      attr_reader :connection

      def scan_preserved_tables
        @preserve_tables.each do |table|
          if database_tables.include?(table)
            scan_foreign_keys(table, nil)
          else
            @issues << Issue.new(table, nil, "preserved table #{table.inspect} does not exist")
          end
        end
      end

      # Follows foreign keys out of cleanable tables whose rows are kept, so
      # that rows referenced by kept rows are preserved as well. Repeats until
      # the kept set stops growing.
      def scan_transitive_references
        scanned_counts = {}
        loop do
          progressed = false
          @kept.keys.each do |table|
            next unless clean_table?(table)

            count = kept_value_count(table)
            next if scanned_counts[table] == count

            scanned_counts[table] = count
            progressed = true if scan_foreign_keys(table, kept_filter(table))
          end
          break unless progressed
        end
      end

      # Scans the outgoing foreign keys of +table+. +filter+ restricts the
      # rows whose references are honored (nil means every row). Returns true
      # when new referenced values were discovered.
      def scan_foreign_keys(table, filter)
        added = false
        connection.foreign_keys(table).each do |foreign_key|
          column = foreign_key.column
          if column.is_a?(Array)
            @issues << Issue.new(table, column.join(", "), "composite foreign keys are not supported")
            next
          end

          referenced_table = foreign_key.to_table
          referenced_column = foreign_key.primary_key || "id"
          unless database_tables.include?(referenced_table)
            @issues << Issue.new(table, column, "references unknown table #{referenced_table.inspect}")
            next
          end

          values = referenced_values(table, column, filter)
          next if values.empty?

          missing = values - existing_values(referenced_table, referenced_column, values)
          unless missing.empty?
            @issues << Issue.new(table, column, "references missing rows in #{referenced_table}.#{referenced_column}: #{missing.inspect}")
          end

          next unless clean_table?(referenced_table)

          values.each do |value|
            sources = @kept[referenced_table][referenced_column][value]
            source = { table: table, column: column }
            added = true if sources.empty?
            sources << source unless sources.include?(source)
          end
        end
        added
      end

      def build_references
        @references = @kept.flat_map do |table, columns|
          columns.map do |column, values|
            Reference.new(table, column, values.keys, values.values.flatten.uniq)
          end
        end
      end

      def build_statements
        @statements = @clean_tables.map do |unqualified, table|
          kept = @kept.key?(unqualified) ? @kept[unqualified] : {}
          if kept.empty?
            Statement.new(table, "DELETE FROM #{quote_table(table)} WHERE 1=1", {})
          else
            conditions = kept.map do |column, values|
              quoted_column = quote_column(column)
              quoted_values = values.keys.map { |value| connection.quote(value) }.join(", ")
              "(#{quoted_column} IS NULL OR #{quoted_column} NOT IN (#{quoted_values}))"
            end
            Statement.new(table, "DELETE FROM #{quote_table(table)} WHERE #{conditions.join(' AND ')}", kept.transform_values(&:keys))
          end
        end
      end

      def referenced_values(table, column, filter)
        quoted_column = quote_column(column)
        sql = "SELECT DISTINCT #{quoted_column} FROM #{quote_table(table)} WHERE #{quoted_column} IS NOT NULL"
        sql += " AND (#{filter})" if filter
        connection.select_values(sql)
      end

      def existing_values(table, column, values)
        quoted_column = quote_column(column)
        quoted_values = values.map { |value| connection.quote(value) }.join(", ")
        connection.select_values("SELECT DISTINCT #{quoted_column} FROM #{quote_table(table)} WHERE #{quoted_column} IN (#{quoted_values})")
      end

      def kept_filter(table)
        @kept[table].map do |column, values|
          quoted_values = values.keys.map { |value| connection.quote(value) }.join(", ")
          "#{quote_column(column)} IN (#{quoted_values})"
        end.join(" OR ")
      end

      def kept_value_count(table)
        @kept[table].values.sum(&:size)
      end

      def clean_table?(table)
        @clean_tables.key?(table)
      end

      def database_tables
        @database_tables ||= connection.tables
      end

      def quote_table(table)
        connection.quote_table_name(table)
      end

      def quote_column(column)
        connection.quote_column_name(column)
      end
    end
  end
end
