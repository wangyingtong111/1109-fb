require 'support/database_helper'
require 'database_cleaner/active_record/deletion'

RSpec.describe DatabaseCleaner::ActiveRecord::Deletion do
  subject(:strategy) { described_class.new }

  DatabaseHelper.with_all_dbs do |helper|
    context "using a #{helper.db} connection" do
      around do |example|
        helper.setup
        example.run
        helper.teardown
      end

      let(:connection) { helper.connection }

      describe '#clean' do
        before do
          # Clean should not try to delete from database views. If it does, it will raise an error
          connection.execute "CREATE VIEW view1 AS SELECT * FROM schema_migrations;"
        end

        after do
          connection.execute "DROP VIEW view1"
        end

        context "with records" do
          before do
            2.times { User.create! }
            2.times { Agent.create! }
          end

          it "should delete from all tables" do
            expect { strategy.clean }
              .to change { [User.count, Agent.count] }
              .from([2,2])
              .to([0,0])
          end

          it "should not reset AUTO_INCREMENT index of table" do
            strategy.clean
            expect(User.create.id).to eq 3
          end

          context "reset_ids option set to true" do
            subject(:strategy) { described_class.new(reset_ids: true) }
            it "should reset AUTO_INCREMENT index of table" do
              strategy.clean
              expect(User.create.id).to eq 1
            end
          end

          it "should delete from all tables except for schema_migrations" do
            expect { strategy.clean }
              .to_not change { connection.select_value("select count(*) from schema_migrations;").to_i }
              .from(2)
          end

          it "should only delete from the tables specified in the :only option when provided" do
            expect { described_class.new(only: ['agents']).clean }
              .to change { [User.count, Agent.count] }
              .from([2,2])
              .to([2,0])
          end

          it "should not delete from the tables specified in the :except option" do
            expect { described_class.new(except: ['users']).clean }
              .to change { [User.count, Agent.count] }
              .from([2,2])
              .to([2,0])
          end

          it "should raise an error when invalid options are provided" do
            expect { described_class.new(foo: 'bar') }.to raise_error(ArgumentError)
          end

          it "should not delete from views" do
            allow(strategy.send(:connection)).to receive(:database_cleaner_view_cache).and_return(["users"])

            expect { strategy.clean }
              .to change { [User.count, Agent.count] }
              .from([2,2])
              .to([2,0])
          end
        end

        context "with an atomic round over the selected tables" do
          let(:atomic_strategy) do
            described_class.new(only: %w[cleandb_aa cleandb_bb], reset_ids: true)
          end

          before do
            connection.execute "CREATE TABLE cleandb_aa (id INTEGER PRIMARY KEY AUTOINCREMENT)"
            connection.execute "INSERT INTO cleandb_aa VALUES (7)"
            connection.execute "CREATE TABLE cleandb_bb (n INTEGER)"
            connection.execute "INSERT INTO cleandb_bb VALUES (8)"
            connection.execute <<~SQL
              CREATE TRIGGER cleandb_refusal BEFORE DELETE ON cleandb_bb
              BEGIN
                SELECT RAISE(ABORT, 'local refusal');
              END
            SQL
          end

          after do
            connection.execute "DROP TRIGGER IF EXISTS cleandb_refusal"
            connection.execute "DROP TABLE IF EXISTS cleandb_bb"
            connection.execute "DROP TABLE IF EXISTS cleandb_aa"
          end

          it "rolls back deleted rows and reset sequences when a later table rejects the cleanup" do
            expect { atomic_strategy.clean }.to raise_error(ActiveRecord::StatementInvalid) do |error|
              expect(error.message).to include("local refusal")
              expect(error.cleanup_table).to eq("cleandb_bb")
              expect(error.cleanup_scope).to eq(%w[cleandb_aa cleandb_bb])
            end

            expect(connection.select_values("SELECT id FROM cleandb_aa")).to eq([7])
            expect(connection.select_values("SELECT n FROM cleandb_bb")).to eq([8])
            expect(connection.select_value("SELECT seq FROM sqlite_sequence WHERE name = 'cleandb_aa'").to_i).to eq(7)

            connection.execute "INSERT INTO cleandb_aa (id) VALUES (NULL)"
            expect(connection.select_values("SELECT id FROM cleandb_aa")).to eq([7, 8])
          end

          it "commits the whole round when the trigger is removed and the cleanup is retried" do
            expect { atomic_strategy.clean }.to raise_error(ActiveRecord::StatementInvalid)
            connection.execute "DROP TRIGGER cleandb_refusal"

            expect { atomic_strategy.clean }.not_to raise_error
            expect(connection.select_values("SELECT id FROM cleandb_aa")).to eq([])
            expect(connection.select_values("SELECT n FROM cleandb_bb")).to eq([])

            connection.execute "INSERT INTO cleandb_aa (id) VALUES (NULL)"
            expect(connection.select_values("SELECT id FROM cleandb_aa")).to eq([1])
          end

          it "rolls back only this round inside a caller-owned transaction via a savepoint" do
            connection.begin_transaction
            connection.execute "CREATE TABLE caller_marker (x INTEGER)"
            connection.execute "INSERT INTO caller_marker VALUES (42)"

            expect { atomic_strategy.clean }.to raise_error(ActiveRecord::StatementInvalid)

            expect(connection.open_transactions).to eq(1)
            expect(connection.select_values("SELECT id FROM cleandb_aa")).to eq([7])
            expect(connection.select_values("SELECT n FROM cleandb_bb")).to eq([8])
            expect(connection.select_value("SELECT x FROM caller_marker").to_i).to eq(42)

            connection.execute "INSERT INTO cleandb_bb VALUES (9)"
            connection.commit_transaction

            expect(connection.open_transactions).to eq(0)
            expect(connection.select_values("SELECT n FROM cleandb_bb").sort).to eq([8, 9])
            expect(connection.select_value("SELECT count(*) FROM caller_marker").to_i).to eq(1)
          end

          it "returns the connection to the pool after a failed round" do
            expect { atomic_strategy.clean }.to raise_error(ActiveRecord::StatementInvalid)
            expect(ActiveRecord::Base.connection_pool.active_connection?).to be_nil
          end

          it "keeps the legacy table-by-table behavior when atomic is disabled" do
            legacy_strategy = described_class.new(
              only: %w[cleandb_aa cleandb_bb],
              reset_ids: true,
              atomic: false
            )

            expect { legacy_strategy.clean }.to raise_error(ActiveRecord::StatementInvalid) do |error|
              expect(error.cleanup_table).to eq("cleandb_bb")
            end

            expect(connection.select_values("SELECT id FROM cleandb_aa")).to eq([])
            expect(connection.select_values("SELECT n FROM cleandb_bb")).to eq([8])
          end
        end if helper.db == :sqlite3

        describe "with pre_count optimization option" do
          subject(:strategy) { described_class.new(pre_count: true) }

          it "only delete from non-empty tables" do
            User.create!

            expect(strategy).to receive(:delete_table).with(strategy.send(:connection), 'users')
            strategy.clean
          end
        end

        context 'when :cache_tables is set to true' do
          subject(:strategy) { described_class.new(cache_tables: true) }

          it 'caches the list of tables to be deleted from' do
            if [:mysql2, :trilogy].include?(helper.db)
              expect(strategy).to receive(:build_table_stats_query).once.and_return("")
            elsif helper.db == :postgres
              expect(strategy.send(:connection)).to receive(:tables_with_schema).once.and_return([])
            else
              expect(strategy.send(:connection)).to receive(:database_tables).once.and_return([])
            end

            strategy.clean
            strategy.clean
          end
        end

        context 'when :cache_tables is set to false' do
          subject(:strategy) { described_class.new(cache_tables: false) }

          it 'does not cache the list of tables to be deleted from' do
            if [:mysql2, :trilogy].include?(helper.db)
              expect(strategy).to receive(:build_table_stats_query).twice.and_return("")
            elsif helper.db == :postgres
              expect(strategy.send(:connection)).to receive(:tables_with_schema).twice.and_return([])
            else
              expect(strategy.send(:connection)).to receive(:database_tables).twice.and_return([])
            end

            strategy.clean
            strategy.clean
          end
        end
      end
    end
  end
end
