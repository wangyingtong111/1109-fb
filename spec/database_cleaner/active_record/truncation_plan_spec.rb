require "tmpdir"
require "database_cleaner/active_record/truncation"

class TruncationPlanDatabaseA < ActiveRecord::Base
  self.abstract_class = true
end

class TruncationPlanDatabaseB < ActiveRecord::Base
  self.abstract_class = true
end

RSpec.describe DatabaseCleaner::ActiveRecord::Truncation do
  around do |example|
    Dir.mktmpdir("database-cleaner-plan") do |dir|
      TruncationPlanDatabaseA.establish_connection(
        adapter: "sqlite3",
        database: File.join(dir, "a.sqlite3")
      )
      TruncationPlanDatabaseB.establish_connection(
        adapter: "sqlite3",
        database: File.join(dir, "b.sqlite3")
      )

      example.run
    ensure
      TruncationPlanDatabaseA.connection_pool.disconnect! rescue nil
      TruncationPlanDatabaseB.connection_pool.disconnect! rescue nil
    end
  end

  def execute_on(database, sql)
    database.connection.execute(sql)
  end

  def create_table(database, name, sql = "id INTEGER PRIMARY KEY, name VARCHAR(255)")
    execute_on(database, "CREATE TABLE #{name} (#{sql})")
  end

  def row_count(database, table)
    database.connection.select_value("SELECT COUNT(*) FROM #{table}").to_i
  end

  def add_row(database, table)
    execute_on(database, "INSERT INTO #{table} (name) VALUES ('row')")
  end

  let(:strategy) do
    described_class.new(cache_tables: false).tap do |subject|
      subject.db = TruncationPlanDatabaseA
    end
  end

  it "discovers tables created after an earlier cleanup without mutating :only" do
    create_table(TruncationPlanDatabaseA, "users")
    add_row(TruncationPlanDatabaseA, "users")

    strategy.clean
    create_table(TruncationPlanDatabaseA, "events")
    add_row(TruncationPlanDatabaseA, "events")

    plan = strategy.plan
    expect(plan.tables).to include("users", "events")
    expect(plan.only).to eq([])

    strategy.clean
    expect(row_count(TruncationPlanDatabaseA, "events")).to eq(0)
  end

  it "keeps explicit :only independent from later discovery" do
    create_table(TruncationPlanDatabaseA, "users")
    create_table(TruncationPlanDatabaseA, "events")
    add_row(TruncationPlanDatabaseA, "users")
    add_row(TruncationPlanDatabaseA, "events")

    explicit = described_class.new(only: ["users"], cache_tables: false)
    explicit.db = TruncationPlanDatabaseA

    create_table(TruncationPlanDatabaseA, "late_events")
    add_row(TruncationPlanDatabaseA, "late_events")

    plan = explicit.preview
    expect(plan.only).to eq(["users"])
    expect(plan.candidates).to include("users", "events", "late_events")
    expect(plan.tables).to eq(["users"])

    explicit.clean(plan)
    expect(row_count(TruncationPlanDatabaseA, "users")).to eq(0)
    expect(row_count(TruncationPlanDatabaseA, "events")).to eq(1)
    expect(row_count(TruncationPlanDatabaseA, "late_events")).to eq(1)
  end

  it "records explicit exclusions, views and migration tables separately" do
    create_table(TruncationPlanDatabaseA, "users")
    create_table(TruncationPlanDatabaseA, "ignored_events")
    create_table(TruncationPlanDatabaseA, "schema_migrations", "version VARCHAR(255)")
    create_table(TruncationPlanDatabaseA, "ar_internal_metadata", "key VARCHAR(255), value VARCHAR(255)")
    execute_on(TruncationPlanDatabaseA, "CREATE VIEW user_view AS SELECT * FROM users")

    plan = described_class.new(except: ["ignored_events"], cache_tables: false).tap do |subject|
      subject.db = TruncationPlanDatabaseA
    end.plan

    expect(plan.except).to eq(["ignored_events"])
    expect(plan.excluded_tables).to include("ignored_events", "user_view", "schema_migrations")
    expect(plan.views).to include("user_view")
    expect(plan.migrations).to include("schema_migrations", "ar_internal_metadata")
    expect(plan.tables).to eq(["users"])
  end

  it "uses each connection's current views and migration tables for automatic exclusions" do
    create_table(TruncationPlanDatabaseA, "users")
    create_table(TruncationPlanDatabaseA, "schema_migrations", "version VARCHAR(255)")
    execute_on(TruncationPlanDatabaseA, "CREATE VIEW a_view AS SELECT * FROM users")

    create_table(TruncationPlanDatabaseB, "users")
    execute_on(TruncationPlanDatabaseB, "CREATE VIEW b_view AS SELECT * FROM users")

    plan_a = strategy.plan
    plan_b = described_class.new(cache_tables: false).tap do |subject|
      subject.db = TruncationPlanDatabaseB
    end.plan

    expect(plan_a.views).to eq(["a_view"])
    expect(plan_b.views).to eq(["b_view"])
    expect(plan_a.migrations).to include("schema_migrations")
    expect(plan_b.migrations).not_to include("schema_migrations")
  end

  it "rejects a plan whose table was dropped and recreated before the first delete" do
    create_table(TruncationPlanDatabaseA, "users")
    add_row(TruncationPlanDatabaseA, "users")
    old_plan = strategy.plan

    execute_on(TruncationPlanDatabaseA, "DROP TABLE users")
    create_table(TruncationPlanDatabaseA, "users")
    add_row(TruncationPlanDatabaseA, "users")

    expect { strategy.clean(old_plan) }
      .to raise_error(DatabaseCleaner::ActiveRecord::Truncation::StalePlanError, /Rebuild/)
    expect(row_count(TruncationPlanDatabaseA, "users")).to eq(1)
  end

  it "rejects a plan after switching to another database without cleaning either side" do
    create_table(TruncationPlanDatabaseA, "users")
    create_table(TruncationPlanDatabaseB, "users")
    add_row(TruncationPlanDatabaseA, "users")
    add_row(TruncationPlanDatabaseB, "users")

    old_plan = strategy.plan
    strategy.db = TruncationPlanDatabaseB

    expect { old_plan.clean }
      .to raise_error(DatabaseCleaner::ActiveRecord::Truncation::StalePlanError)
    expect(row_count(TruncationPlanDatabaseA, "users")).to eq(1)
    expect(row_count(TruncationPlanDatabaseB, "users")).to eq(1)

    fresh_plan = strategy.plan
    expect(fresh_plan.tables).to eq(["users"])
    strategy.clean(fresh_plan)
    expect(row_count(TruncationPlanDatabaseB, "users")).to eq(0)
    expect(row_count(TruncationPlanDatabaseA, "users")).to eq(1)
  end

  it "reports the pre_count mode and uses the same planned candidates" do
    create_table(TruncationPlanDatabaseA, "users")
    create_table(TruncationPlanDatabaseA, "empty_events")
    add_row(TruncationPlanDatabaseA, "users")

    counted = described_class.new(pre_count: true, cache_tables: false)
    counted.db = TruncationPlanDatabaseA
    plan = counted.plan

    expect(plan.pre_count?).to eq(true)
    expect(plan.tables).to include("users", "empty_events")

    counted.clean(plan)
    expect(row_count(TruncationPlanDatabaseA, "users")).to eq(0)
  end
end
