# frozen_string_literal: true

require "spec_helper"

RSpec.describe "Active Record With CTE dependency planning" do
  let(:outer_z_source) { User.where(personal_id: 2) }

  # alpha references the outer z_source by name, while a nested sub-subquery
  # declares its own same-named z_source that must stay in its inner scope.
  let(:inner_z_source) { User.where(name: "inner-z") }
  let(:alpha_expression) do
    inner_sub = User.with(z_source: inner_z_source).where("personal_id > ?", 0)
    User.where("name IN (SELECT name FROM z_source)")
        .where("id IN (?)", inner_sub.select(:id))
  end

  describe "without opting in" do
    it "keeps the FIFO registration order" do
      query = User.with(alpha: alpha_expression).with.materialized(z_source: outer_z_source)

      expect(query.cte.with_keys).to eq(%i[alpha z_source])
      expect(query.to_sql).to match(/WITH "alpha" AS .*"z_source" AS MATERIALIZED/m)
    end
  end

  describe "with explicit dependencies" do
    let(:query) do
      User.with(alpha: alpha_expression)
          .with.dependencies(alpha: %i[z_source])
          .with.materialized(z_source: outer_z_source)
    end

    it "plans the outer declarations in dependency order" do
      expect(query.cte.with_keys).to eq(%i[z_source alpha])
      expect(query.cte.planned_keys).to eq(%i[z_source alpha])
    end

    it "compiles the depended-on CTE first and keeps its materialized marker" do
      sql = query.to_sql

      expect(sql).to match(/WITH "z_source" AS MATERIALIZED \(SELECT.+users.+WHERE.+personal_id. = 2\)/)
      expect(sql.index('WITH "z_source" AS MATERIALIZED')).to be < sql.index('"alpha" AS (')
      expect(query.cte.materialized_keys).to eq(Set[:z_source])
    end

    it "keeps the nested same-named CTE inside the alpha definition" do
      sql = query.to_sql

      expect(sql).to match(/\(WITH "z_source" AS \(SELECT.+users.+WHERE.+name. = 'inner-z'\).+\)/m)
      expect(sql.scan("MATERIALIZED").count).to eq(1)
      expect(sql).to include(%{WITH "z_source" AS (SELECT "users".* FROM "users" WHERE "users"."name" = 'inner-z')})
      expect(query.cte.dependency_graph.nodes.map(&:name)).to eq(%i[alpha z_source])
    end

    it "uses one shared graph for compilation and checks" do
      graph = query.cte.dependency_graph

      query.to_sql
      query.validate_cte_dependencies!

      expect(query.cte.dependency_graph).to be(graph)
      expect(graph.ordered_names).to eq(%i[z_source alpha])
      expect(graph).to be_valid
    end

    it "preserves registration order for independent CTEs" do
      independent = User.with(a: User.where(personal_id: 1)).with_dependencies({})
      independent = independent.with(b: User.where(personal_id: 2))

      expect(independent.cte.with_keys).to eq(%i[a b])
    end
  end

  describe "dependency validation" do
    it "reports a missing outer dependency from the normal query entry" do
      query = User.with(alpha: alpha_expression)
                  .with.dependencies(alpha: %i[ghost_source])
                  .with(z_source: outer_z_source)

      expect { query.to_sql }.to raise_error(ActiveRecordExtended::CTEDependencyError) do |error|
        expect(error.message).to include("ghost_source")
        expect(error.message).to include("`alpha`")
        expect(error.issues).to include(a_hash_including(type: :missing_dependency,
                                                         dependent: :alpha,
                                                         dependency: :ghost_source))
      end
      expect { query.validate_cte_dependencies! }.to raise_error(ActiveRecordExtended::CTEDependencyError)
    end

    it "reports cyclic dependencies" do
      query = User.with(a: User.where(personal_id: 1))
                  .with.dependencies(a: %i[b], b: %i[a])
      query = query.with(b: User.where(personal_id: 2))

      expect { query.to_sql }.to raise_error(ActiveRecordExtended::CTECycleError, /Circular CTE dependency/)
    end
  end

  describe "recursive CTEs" do
    it "continues to compile with RECURSIVE and is not reordered by the planner" do
      query = User.with.recursive(personal_id_one: User.where(personal_id: 1))
                  .joins("JOIN personal_id_one ON personal_id_one.id = users.id")

      expect(query.to_sql).to match(/WITH RECURSIVE "personal_id_one" AS \(SELECT.+users.+WHERE.+personal_id. = 1\)/)
    end

    it "does not conflict with dependency planning metadata" do
      query = User.with.recursive(tree: User.where(personal_id: 1))
                  .with.dependencies(tree: %i[tree])

      expect(query.to_sql).to include('WITH RECURSIVE "tree" AS')
      expect(query.cte.with_keys).to eq(%i[tree])
    end
  end

  describe "merging fragments" do
    it "propagates the dependency plan through Relation#merge" do
      fragment = User.with(alpha: alpha_expression)
      fragment = fragment.with.dependencies(alpha: %i[z_source])
      fragment = fragment.with.materialized(z_source: outer_z_source)

      merged = User.all.merge(fragment)

      expect(merged.cte.with_keys).to eq(%i[z_source alpha])
      sql = merged.to_sql
      expect(sql.index('WITH "z_source" AS MATERIALIZED')).to be < sql.index('"alpha" AS (')
    end
  end

  describe "model-level entry" do
    it "delegates with_dependencies to the relation" do
      query = User.with_dependencies(alpha: %i[z_source])

      expect(query.cte.dependency_planning?).to be(true)
      expect(query.cte.dependencies).to eq(alpha: Set[:z_source])
    end
  end
end
