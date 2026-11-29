# frozen_string_literal: true

RSpec.describe "discard operation tracking" do
  context "with an operation column" do
    with_model :Post, scope: :all do
      table do |t|
        t.string :title
        t.datetime :discarded_at
        t.string :discarded_operation
        t.timestamps null: false
      end

      model do
        include Discard::Model
      end
    end

    let!(:post) { Post.create!(title: "post") }

    describe "#discard" do
      it "records the generated operation marker" do
        expect { post.discard }.to change { post.reload.discarded_operation }.from(nil)
        expect(post.discard_operation).to eq(post.discarded_operation)
      end

      it "uses a supplied operation marker" do
        post.discard(operation: "close-round-1")
        expect(post.reload.discarded_operation).to eq("close-round-1")
      end

      it "generates a fresh marker for every discard round" do
        other = Post.create!
        post.discard
        other.discard
        expect(post.discarded_operation).not_to eq(other.discarded_operation)
      end

      it "exposes the marker inside discard callbacks" do
        seen = nil
        Post.after_discard { seen = discard_operation }
        post.discard(operation: "round-42")
        expect(seen).to eq("round-42")
      end

      it "keeps plain re-discard a no-op" do
        post.discard(operation: "first")
        expect(post.discard).to be false
        expect(post.reload.discarded_operation).to eq("first")
      end

      it "re-marks an already discarded record when an operation is supplied" do
        post.discard(operation: "first")
        timestamp = post.reload.discarded_at

        expect(post.discard(operation: "second")).to be true
        expect(post.reload.discarded_operation).to eq("second")
        expect(post.reload.discarded_at).to eq(timestamp)
      end
    end

    describe "#undiscard" do
      it "clears the operation marker together with the discard timestamp" do
        post.discard(operation: "round-1")
        post.undiscard
        expect(post.reload).to be_kept
        expect(post.reload.discarded_operation).to be_nil
      end

      it "exposes the reverted marker inside undiscard callbacks" do
        seen = nil
        Post.before_undiscard { seen = discard_operation }
        post.discard(operation: "round-7")
        post.undiscard
        expect(seen).to eq("round-7")
      end
    end

    describe ".discarded_by_operation" do
      it "finds only records carrying the given marker" do
        post.discard(operation: "round-1")
        other = Post.create!
        other.discard(operation: "round-2")

        expect(Post.discarded_by_operation("round-1")).to eq([post])
        expect(Post.discarded_by_operation("round-2")).to eq([other])
        expect(Post.discarded_by_operation("round-3")).to eq([])
      end
    end

    describe ".undiscard_all" do
      it "only restores records matching the supplied operation" do
        post.discard(operation: "round-1")
        other = Post.create!
        other.discard(operation: "round-2")

        restored = Post.undiscard_all(operation: "round-1")

        expect(restored).to eq([post])
        expect(post.reload).to be_kept
        expect(other.reload).to be_discarded
      end

      it "restores every discarded record without an operation filter" do
        post.discard(operation: "round-1")
        other = Post.create!
        other.discard(operation: "round-2")

        expect(Post.undiscard_all.map(&:id).sort).to eq([post.id, other.id])
      end

      it "can be retried after a partial failure without touching other rounds" do
        failing = Post.create!(title: "failing")
        ok = Post.create!(title: "ok")
        Post.before_undiscard { throw(:abort) if title == "failing" }

        post.discard(operation: "round-1")
        failing.discard(operation: "round-1")
        ok.discard(operation: "round-2")

        first_pass = Post.undiscard_all(operation: "round-1")
        expect(first_pass).to eq([post])
        expect(failing.reload).to be_discarded
        expect(failing.discarded_operation).to eq("round-1")

        retry_pass = Post.undiscard_all(operation: "round-1")
        expect(retry_pass).to eq([failing])
        expect(failing.reload).to be_kept
        expect(ok.reload).to be_discarded
      end
    end

    describe ".discard_all" do
      it "shares one operation marker across the whole round" do
        other = Post.create!
        Post.discard_all(operation: "round-9")

        expect(Post.discarded_by_operation("round-9").map(&:id).sort)
          .to eq([post.id, other.id])
      end

      it "generates a shared marker when none is supplied" do
        other = Post.create!
        Post.discard_all

        markers = Post.discarded.pluck(:discarded_operation)
        expect(markers.compact.size).to eq(2)
        expect(markers.uniq.size).to eq(1)
      end
    end
  end

  context "with a custom operation column" do
    with_model :Post, scope: :all do
      table do |t|
        t.datetime :deleted_at
        t.string :operation_id
        t.timestamps null: false
      end

      model do
        include Discard::Model
        self.discard_column = :deleted_at
        self.discard_operation_column = :operation_id
      end
    end

    it "stores and restores through the custom columns" do
      post = Post.create!
      post.discard(operation: "round-1")
      expect(post.reload.operation_id).to eq("round-1")
      expect(Post.discarded_by_operation("round-1")).to eq([post])

      Post.undiscard_all(operation: "round-1")
      expect(post.reload).to be_kept
      expect(post.reload.operation_id).to be_nil
    end
  end

  context "without an operation column" do
    with_model :LegacyPost, scope: :all do
      table do |t|
        t.datetime :discarded_at
        t.timestamps null: false
      end

      model do
        include Discard::Model
      end
    end

    it "keeps the original behaviour and exposes no marker" do
      post = LegacyPost.create!

      expect(post.discard).to be true
      expect(post.discard_operation).to be_nil
      expect(post.discard).to be false
      expect(post.undiscard).to be true
      expect(LegacyPost.discarded_by_operation("anything")).to eq([])
    end
  end

  context "with parent and child records" do
    with_model :Post, scope: :all do
      table do |t|
        t.belongs_to :board
        t.datetime :discarded_at
        t.string :discarded_operation
        t.timestamps null: false
      end

      model do
        include Discard::Model
      end
    end

    with_model :Board, scope: :all do
      table do |t|
        t.datetime :discarded_at
        t.string :discarded_operation
        t.timestamps null: false
      end

      model do
        include Discard::Model
        has_many :posts

        after_discard do
          posts.discard_all(operation: discard_operation)
        end

        after_undiscard do
          posts.undiscard_all(operation: discard_operation)
        end
      end
    end

    let(:board) { Board.create! }

    it "reopens only the posts that went down with the board" do
      already_down = Post.create!(board: board)
      with_board = Post.create!(board: board)
      later_down = Post.create!(board: board)

      already_down.discard
      board.discard
      close_marker = board.discard_operation

      expect(with_board.reload.discarded_operation).to eq(close_marker)
      expect(later_down.reload.discarded_operation).to eq(close_marker)
      expect(already_down.reload.discarded_operation).not_to eq(close_marker)

      # While closed, operations independently take one post down again.
      later_down.discard(operation: Board.new_discard_operation)

      board.undiscard

      expect(already_down.reload).to be_discarded
      expect(with_board.reload).to be_kept
      expect(later_down.reload).to be_discarded
    end
  end
end
