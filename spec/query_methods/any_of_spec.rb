# frozen_string_literal: true

require "spec_helper"

RSpec.describe "Active Record Any / None of Methods" do
  let!(:one)       { User.create!(personal_id: 1) }
  let!(:two)       { User.create!(personal_id: 2) }
  let!(:three)     { User.create!(personal_id: 3) }

  let!(:tag_one)   { Tag.create!(user_id: one.id) }
  let!(:tag_two)   { Tag.create!(user_id: two.id) }
  let!(:tag_three) { Tag.create!(user_id: three.id) }

  describe "where.any_of/1" do
    it "returns queries that match any of the outlined queries" do
      query = User.where.any_of({ personal_id: 1 }, { personal_id: 2 })
      expect(query).to include(one, two)
      expect(query).not_to include(three)
    end

    it "accepts where query predicates" do
      personal_one = User.where(personal_id: 1)
      personal_two = User.where(personal_id: 2)
      query = User.where.any_of(personal_one, personal_two)

      expect(query).to include(one, two)
      expect(query).not_to include(three)
    end

    it "accepts query strings" do
      personal_one = User.where(personal_id: 1)

      query = User.where.any_of(personal_one, "personal_id > 2")
      expect(query).to include(one, three)
      expect(query).not_to include(two)

      query = User.where.any_of(["personal_id >= ?", 2])
      expect(query).to include(two, three)
      expect(query).not_to include(one)
    end

    context "with relationship queries" do
      it "Finds records that are queried from two or more has_many associations" do
        user_one_tag = Tag.create!(user_id: one.id)
        user_two_tag = Tag.create!(user_id: two.id)
        query = Tag.where.any_of(one.hm_tags, two.hm_tags)

        expect(query).to include(tag_one, tag_two, user_one_tag, user_two_tag)
        expect(query).not_to include(tag_three)
      end

      it "Finds records that are dynamically joined" do
        user_one_tag = Tag.where(users: { id: one.id }).includes(:user).references(:user)
        user_two_tag = Tag.where(users: { id: two.id }).joins(:user)
        query = Tag.where.any_of(user_one_tag, user_two_tag)

        expect(query).to include(tag_one, tag_two)
        expect(query).not_to include(tag_three)
      end

      it "Return matched records of a joined table on the parent level" do
        query = Tag.joins(:user).where.any_of(
          { users: { personal_id: 1 } },
          { users: { personal_id: 3 } }
        )

        expect(query).to include(tag_one, tag_three)
        expect(query).not_to include(tag_two)
      end

      context "with independent association branches" do
        let!(:left_only)  { User.create!(personal_id: 10) }
        let!(:right_only) { User.create!(personal_id: 20) }
        let!(:both_match) { User.create!(personal_id: 30) }
        let!(:unmatched)  { User.create!(personal_id: 40) }

        before do
          Tag.create!(user: left_only, tag_number: 10)
          Tag.create!(user: both_match, tag_number: 10)
          Tag.create!(user: both_match, tag_number: 10)

          ProfileR.create!(user: right_only, dislikes: 5)
          ProfileR.create!(user: both_match, dislikes: 5)
          ProfileR.create!(user: both_match, dislikes: 7)
        end

        let(:left_branch)  { User.joins(:hm_tags).where(tags: { tag_number: 10 }) }
        let(:right_branch) { User.joins(:profile_r).where(profile_rs: { dislikes: 5 }) }

        it "evaluates every branch against its own association without cross-branch joins" do
          query = User.where.any_of(left_branch, right_branch)

          expect(query).to contain_exactly(left_only, right_only, both_match)
          expect(query).not_to include(unmatched)
        end

        it "never returns the same parent record more than once for duplicate associations" do
          query = User.where.any_of(left_branch, right_branch)

          expect(query.to_a.size).to eq(3)
          expect(query.map(&:id).tally.values).to all(eq(1))
          expect(query.pluck(:id).size).to eq(3)
        end

        it "keeps pagination and ordering on the de-duplicated parent set" do
          query = User.where.any_of(left_branch, right_branch)

          expect(query.count).to eq(3)
          expect(query.order(personal_id: :asc).limit(2).pluck(:personal_id)).to eq([10, 20])
          expect(query.order(personal_id: :desc).first).to eq(both_match)
        end

        it "evaluates a branch that binds two columns together on its own" do
          bound_branch = User
                         .joins(:hm_tags)
                         .where(tags: { tag_number: 10 })
                         .where(personal_id: 30)

          query = User.where.any_of(bound_branch, right_branch)

          expect(query).to contain_exactly(right_only, both_match)
        end

        it "still allows eager loading associations through includes / preload" do
          records = User.where.any_of(left_branch, right_branch).includes(:hm_tags).to_a

          expect(records).to contain_exactly(left_only, right_only, both_match)
          expect(records).to all(have_attributes(hm_tags: be_loaded))
        end

        it "preserves conditions already present on the parent relation" do
          query = User.where(personal_id: [10, 20]).where.any_of(left_branch, right_branch)

          expect(query).to contain_exactly(left_only, right_only)
        end

        it "keeps plain branches without association joins on the original predicate path" do
          query = User.where.any_of({ personal_id: 10 }, { personal_id: 20 })

          expect(query.to_sql).not_to include("IN (SELECT")
          expect(query).to contain_exactly(left_only, right_only)
        end

        it "supports none_of with independent association branches" do
          query = User.where.none_of(left_branch, right_branch)

          expect(query).to contain_exactly(one, two, three, unmatched)
          expect(query.map(&:id).tally.values).to all(eq(1))
        end
      end
    end
  end

  describe "where.none_of/1" do
    it "returns queries that match none of the outlined queries" do
      query = User.where.none_of({ personal_id: 1 }, { personal_id: 2 })
      expect(query).to include(three)
      expect(query).not_to include(one, two)
    end

    it "accepts where query predicates" do
      personal_one = User.where(personal_id: 1)
      personal_two = User.where(personal_id: 2)
      query = User.where.none_of(personal_one, personal_two)

      expect(query).to include(three)
      expect(query).not_to include(one, two)
    end

    it "accepts query strings" do
      personal_one = User.where(personal_id: 1)

      query = User.where.none_of(personal_one, "personal_id > 2")
      expect(query).to include(two)
      expect(query).not_to include(one, three)

      query = User.where.none_of(["personal_id >= ?", 2])
      expect(query).to include(one)
      expect(query).not_to include(two, three)
    end

    context "with relationship queries" do
      it "Finds records that are queried from two or more has_many associations" do
        user_one_tag = Tag.create!(user_id: one.id)
        user_two_tag = Tag.create!(user_id: two.id)
        query = Tag.where.none_of(one.hm_tags, two.hm_tags)

        expect(query).to include(tag_three)
        expect(query).not_to include(tag_one, tag_two, user_one_tag, user_two_tag)
      end

      it "Finds records that are dynamically joined" do
        user_one_tag = Tag.where(users: { id: one.id }).includes(:user).references(:user)
        user_two_tag = Tag.where(users: { id: two.id }).joins(:user)
        query = Tag.where.none_of(user_one_tag, user_two_tag)

        expect(query).to include(tag_three)
        expect(query).not_to include(tag_one, tag_two)
      end

      it "Return matched records of a joined table on the parent level" do
        query = Tag.joins(:user).where.none_of(
          { users: { personal_id: 1 } },
          { users: { personal_id: 3 } }
        )

        expect(query).to include(tag_two)
        expect(query).not_to include(tag_one, tag_three)
      end
    end
  end
end
