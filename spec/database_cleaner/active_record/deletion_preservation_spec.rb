require 'support/database_helper'
require 'database_cleaner/active_record/deletion'

RSpec.describe DatabaseCleaner::ActiveRecord::Deletion do
  DatabaseHelper.with_all_dbs do |helper|
    context "using a #{helper.db} connection" do
      around do |example|
        helper.setup
        example.run
        helper.teardown
      end

      let(:connection) { helper.connection }

      before do
        connection.execute "CREATE TABLE regions (id INTEGER PRIMARY KEY, name VARCHAR(255));"
        connection.execute "CREATE TABLE catalogs (id INTEGER PRIMARY KEY, region_id INTEGER, name VARCHAR(255), FOREIGN KEY(region_id) REFERENCES regions(id));"
        connection.execute "CREATE TABLE cached_query_results (id INTEGER PRIMARY KEY, catalog_id INTEGER, FOREIGN KEY(catalog_id) REFERENCES catalogs(id));"
        connection.execute "CREATE TABLE saved_reports (id INTEGER PRIMARY KEY, catalog_id INTEGER, FOREIGN KEY(catalog_id) REFERENCES catalogs(id));"
        connection.execute "CREATE TABLE search_filters (id INTEGER PRIMARY KEY, catalog_id INTEGER, FOREIGN KEY(catalog_id) REFERENCES catalogs(id));"

        insert 'regions', id: 1, name: 'region one'
        insert 'regions', id: 2, name: 'region two'
        insert 'catalogs', id: 1, region_id: 1, name: 'catalog one'
        insert 'catalogs', id: 2, region_id: 2, name: 'catalog two'
        insert 'cached_query_results', id: 1, catalog_id: 1
        insert 'saved_reports', id: 1, catalog_id: 1
        insert 'search_filters', id: 1, catalog_id: 2
      end

      after do
        connection.execute "DROP TABLE search_filters;"
        connection.execute "DROP TABLE saved_reports;"
        connection.execute "DROP TABLE cached_query_results;"
        connection.execute "DROP TABLE catalogs;"
        connection.execute "DROP TABLE regions;"
      end

      def insert(table, attributes)
        columns = attributes.keys.join(', ')
        quoted = attributes.values.map { |value| connection.quote(value) }.join(', ')
        connection.execute "INSERT INTO #{table} (#{columns}) VALUES (#{quoted})"
      end

      def values(table, column = 'id')
        connection.select_values("SELECT #{column} FROM #{table} ORDER BY #{column}")
      end

      def dangling_count(from_table, from_column, to_table, to_column)
        connection.select_value(<<-SQL).to_i
          SELECT COUNT(*) FROM #{from_table} f
          LEFT JOIN #{to_table} t ON t.#{to_column} = f.#{from_column}
          WHERE f.#{from_column} IS NOT NULL AND t.#{to_column} IS NULL
        SQL
      end

      describe '#clean with the :preserve option' do
        subject(:strategy) { described_class.new(preserve: %w[cached_query_results]) }

        it 'keeps only the parent key actually referenced by the preserved table' do
          strategy.clean

          expect(values('cached_query_results')).to eq [1]
          expect(values('catalogs')).to eq [1]
          expect(values('search_filters')).to eq []
        end

        it 'leaves the database referentially clean' do
          strategy.clean

          expect(dangling_count('cached_query_results', 'catalog_id', 'catalogs', 'id')).to eq 0
          expect(dangling_count('saved_reports', 'catalog_id', 'catalogs', 'id')).to eq 0
          expect(dangling_count('catalogs', 'region_id', 'regions', 'id')).to eq 0

          if helper.db == :sqlite3
            expect(connection.select_rows('PRAGMA foreign_key_check')).to eq []
          end
        end

        it 'preserves references transitively across a two-level chain' do
          strategy.clean

          expect(values('regions')).to eq [1]
        end

        it 'reports why each row was preserved' do
          references = strategy.preserved_references

          catalogs = references.find { |reference| reference.table == 'catalogs' }
          expect(catalogs.column).to eq 'id'
          expect(catalogs.values).to eq [1]
          expect(catalogs.referenced_by).to eq [{ table: 'cached_query_results', column: 'catalog_id' }]

          regions = references.find { |reference| reference.table == 'regions' }
          expect(regions.column).to eq 'id'
          expect(regions.values).to eq [1]
          expect(regions.referenced_by).to eq [{ table: 'catalogs', column: 'region_id' }]
        end

        it 'exposes the deletion plan separately from the preserved references' do
          statements = strategy.deletion_plan

          catalogs = statements.find { |statement| statement.table.split('.').last == 'catalogs' }
          expect(catalogs.sql).to match(/DELETE FROM .*catalogs.* WHERE /)
          expect(catalogs.sql).to include('NOT IN')
          expect(catalogs.kept).to eq('id' => [1])

          search_filters = statements.find { |statement| statement.table.split('.').last == 'search_filters' }
          expect(search_filters.sql).to include('WHERE 1=1')
          expect(search_filters.kept).to eq({})

          expect(strategy.preserved_references.map(&:table)).to contain_exactly('catalogs', 'regions')

          # reading the plan does not execute anything
          expect(values('catalogs')).to eq [1, 2]
        end

        it 'still raises an error when invalid options are provided alongside :preserve' do
          expect { described_class.new(preserve: %w[cached_query_results], foo: 'bar') }.to raise_error(ArgumentError)
        end
      end

      context 'when two preserved tables reference the same parent row' do
        subject(:strategy) { described_class.new(preserve: %w[cached_query_results saved_reports]) }

        it 'keeps a single copy of the parent row without excluding the whole table' do
          catalogs = strategy.preserved_references.find { |reference| reference.table == 'catalogs' }
          expect(catalogs.values).to eq [1]
          expect(catalogs.referenced_by).to contain_exactly(
            { table: 'cached_query_results', column: 'catalog_id' },
            { table: 'saved_reports', column: 'catalog_id' }
          )

          strategy.clean

          expect(values('catalogs')).to eq [1]
          expect(values('cached_query_results')).to eq [1]
          expect(values('saved_reports')).to eq [1]
        end
      end

      describe '#unverifiable_references' do
        it 'reports preserved tables that do not exist before anything is executed' do
          strategy = described_class.new(preserve: %w[cached_query_results missing_table])

          issues = strategy.unverifiable_references
          expect(issues.map(&:table)).to include('missing_table')

          expect(values('catalogs')).to eq [1, 2]
        end

        it 'reports composite foreign keys it cannot honor' do
          connection.execute "CREATE TABLE composite_parents (a INTEGER, b INTEGER, PRIMARY KEY (a, b));"
          connection.execute "CREATE TABLE composite_children (id INTEGER PRIMARY KEY, a INTEGER, b INTEGER, FOREIGN KEY (a, b) REFERENCES composite_parents (a, b));"

          strategy = described_class.new(preserve: %w[composite_children])
          issues = strategy.unverifiable_references

          expect(issues.map(&:table)).to include('composite_children')
          expect(issues.map(&:reason).join).to match(/composite/i)
        end

        it 'reports references to rows that no longer exist', if: helper.db != :postgres do
          case helper.db
          when :sqlite3
            connection.execute "PRAGMA foreign_keys = OFF"
          else
            connection.execute "SET FOREIGN_KEY_CHECKS = 0"
          end
          insert 'cached_query_results', id: 99, catalog_id: 999
          case helper.db
          when :sqlite3
            connection.execute "PRAGMA foreign_keys = ON"
          else
            connection.execute "SET FOREIGN_KEY_CHECKS = 1"
          end

          strategy = described_class.new(preserve: %w[cached_query_results])
          issues = strategy.unverifiable_references

          expect(issues.map(&:table)).to include('cached_query_results')
          expect(issues.map(&:reason).join).to include('999')
        end
      end

      describe 'cleaning everything from scratch' do
        it 'remains available through the existing entry point' do
          described_class.new.clean

          expect(values('cached_query_results')).to eq []
          expect(values('catalogs')).to eq []
          expect(values('regions')).to eq []
        end

        it 'does not preserve references through the :except option alone' do
          described_class.new(except: %w[cached_query_results]).clean

          expect(values('cached_query_results')).to eq [1]
          expect(values('catalogs')).to eq []
        end
      end
    end
  end
end
