# frozen_string_literal: true

require "spec_helper"

RSpec.describe "Active Record Either Methods with same-table associations" do
  class EitherMeasurement < ApplicationRecord
    self.table_name = "either_measurements"
  end

  class EitherReport < ApplicationRecord
    self.table_name = "either_reports"

    belongs_to :primary_measurement,
               class_name: "EitherMeasurement",
               foreign_key: "primary_measurement_id",
               optional: true
    belongs_to :backup_measurement,
               class_name: "EitherMeasurement",
               foreign_key: "backup_measurement_id",
               optional: true
  end

  before(:all) do
    ActiveRecord::Base.connection.create_table(:either_measurements, force: true) do |t|
      t.integer :value
    end

    ActiveRecord::Base.connection.create_table(:either_reports, force: true) do |t|
      t.string :name
      t.integer :primary_measurement_id
      t.integer :backup_measurement_id
    end
  end

  after(:all) do
    ActiveRecord::Base.connection.drop_table(:either_reports, if_exists: true)
    ActiveRecord::Base.connection.drop_table(:either_measurements, if_exists: true)
  end

  before do
    EitherReport.delete_all
    EitherMeasurement.delete_all
  end

  let!(:backup_value)    { EitherMeasurement.create!(value: 7) }
  let!(:primary_value)   { EitherMeasurement.create!(value: 3) }
  let!(:primary_null)    { EitherMeasurement.create!(value: nil) }
  let!(:backup_for_both) { EitherMeasurement.create!(value: 9) }

  let!(:backup_only) do
    EitherReport.create!(name: "backup_only", backup_measurement: backup_value)
  end
  let!(:primary_only) do
    EitherReport.create!(name: "primary_only", primary_measurement: primary_value)
  end
  let!(:both_primary_null) do
    EitherReport.create!(
      name: "both_primary_null",
      primary_measurement: primary_null,
      backup_measurement: backup_for_both
    )
  end

  def aliased_join(table, sql)
    sql[/JOIN "#{table}"(?: AS)? "([^"]+)"/, 1]
  end

  def nulls_first?
    ActiveRecord::Base.connection.adapter_name.downcase.include?("sqlite")
  end

  describe ".either_order/2" do
    it "keeps the two association reads tied to their own measurement rows" do
      expect(backup_only.primary_measurement).to be_nil
      expect(backup_only.backup_measurement).to eq(backup_value)
      expect(primary_only.primary_measurement).to eq(primary_value)
      expect(primary_only.backup_measurement).to be_nil
      expect(both_primary_null.primary_measurement).to eq(primary_null)
      expect(both_primary_null.primary_measurement.value).to be_nil
      expect(both_primary_null.backup_measurement).to eq(backup_for_both)
    end

    it "orders same-table paths by their own aliased columns with the default fallback strategy" do
      asc_ids  = EitherReport.either_order(:asc, primary_measurement: :value, backup_measurement: :value).pluck(:id)
      desc_ids = EitherReport.either_order(:desc, primary_measurement: :value, backup_measurement: :value).pluck(:id)

      expect(asc_ids).to eq([primary_only.id, backup_only.id, both_primary_null.id])
      expect(desc_ids).to eq([both_primary_null.id, backup_only.id, primary_only.id])
    end

    it "references the distinct aliases assigned to each same-table association" do
      sql = EitherReport.either_order(:asc, primary_measurement: :value, backup_measurement: :value).to_sql
      backup_alias = aliased_join("either_measurements", sql)

      expect(backup_alias).to be_present
      expect(backup_alias).not_to eq("either_measurements")
      expect(sql).to include(
        "CASE WHEN either_measurements.value IS NULL " \
        "THEN #{backup_alias}.value " \
        "ELSE either_measurements.value END"
      )
      expect(sql).to end_with("asc")
    end

    it "preserves the explicit sort direction with the aliased .either_orders call" do
      sql = EitherReport.either_orders(:desc, primary_measurement: :value, backup_measurement: :value).to_sql
      expect(sql).to include("CASE WHEN either_measurements.value IS NULL")
      expect(sql).to end_with("desc")
    end

    context "when an ordinary join to the same table already exists on the chain" do
      it "maps each path to the alias the current relation actually compiles" do
        sql = EitherReport.joins(:backup_measurement)
                          .either_order(:asc, primary_measurement: :value, backup_measurement: :value)
                          .to_sql
        primary_alias = aliased_join("either_measurements", sql)

        expect(sql).to include(
          'INNER JOIN "either_measurements" ON ' \
          '"either_measurements"."id" = "either_reports"."backup_measurement_id"'
        )
        expect(primary_alias).to be_present
        expect(primary_alias).not_to eq("either_measurements")
        expect(sql).to include(
          "CASE WHEN #{primary_alias}.value IS NULL " \
          "THEN either_measurements.value " \
          "ELSE #{primary_alias}.value END"
        )
      end
    end

    context "with an explicit null_strategy" do
      it "uses the backup only when the primary association row itself is missing" do
        sql = EitherReport.either_order(
          :asc,
          primary_measurement: :value,
          backup_measurement: :value,
          null_strategy: :keep
        ).to_sql
        backup_alias = aliased_join("either_measurements", sql)

        expect(sql).to include(
          "CASE WHEN either_measurements.id IS NULL " \
          "THEN #{backup_alias}.value " \
          "ELSE either_measurements.value END"
        )
      end

      it "keeps a present-but-NULL primary value instead of borrowing the backup" do
        asc_ids = EitherReport.either_order(
          :asc, primary_measurement: :value, backup_measurement: :value, null_strategy: :keep
        ).pluck(:id)
        desc_ids = EitherReport.either_order(
          :desc, primary_measurement: :value, backup_measurement: :value, null_strategy: :keep
        ).pluck(:id)

        if nulls_first?
          expect(asc_ids).to eq([both_primary_null.id, primary_only.id, backup_only.id])
          expect(desc_ids).to eq([backup_only.id, primary_only.id, both_primary_null.id])
        else
          expect(asc_ids).to eq([primary_only.id, backup_only.id, both_primary_null.id])
          expect(desc_ids).to eq([both_primary_null.id, backup_only.id, primary_only.id])
        end
      end

      it "accepts string strategy names and alternate option keys" do
        sql = EitherReport.either_order(
          :desc,
          primary_measurement: :value,
          backup_measurement: :value,
          on_null: "keep_null"
        ).to_sql

        expect(sql).to include("CASE WHEN either_measurements.id IS NULL")
        expect(sql).to end_with("desc")
      end

      it "raises on an unknown strategy" do
        expect do
          EitherReport.either_order(
            :asc,
            primary_measurement: :value,
            backup_measurement: :value,
            null_strategy: :bogus
          ).to_sql
        end.to raise_error(ArgumentError, /null_strategy/)
      end
    end

    it "does not stack order actions when the same chain is compiled repeatedly" do
      query = EitherReport.either_order(:asc, primary_measurement: :value, backup_measurement: :value)

      expect(query.order_values.size).to eq(1)
      expect(query.to_sql).to eq(query.to_sql)
      expect(query.to_sql.scan(/ORDER BY/i).length).to eq(1)
      expect(query.to_a.map(&:id)).to eq(query.to_a.map(&:id))
    end
  end
end
