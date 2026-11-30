module Interactor
  describe Context do
    describe "#fork" do
      let(:context) { Context.new(version: "v1", items: ["seed"], nested: {a: [1]}) }

      it "copies only the declared input keys" do
        forked = context.fork([:version])

        expect(forked.to_h).to eq(version: "v1")
      end

      it "returns a distinct context" do
        forked = context.fork([:version])

        expect(forked).not_to equal(context)
        expect(forked).to be_a(Context)
      end

      it "deep duplicates nested arrays" do
        forked = context.fork([:items])
        forked.items << "branch"

        expect(context.items).to eq(["seed"])
      end

      it "deep duplicates nested hashes and their contents" do
        forked = context.fork([:nested])
        forked.nested[:a] << 2

        expect(context.nested).to eq(a: [1])
      end

      it "starts successful without rollback tracking" do
        context.called!(double(:interactor))

        forked = context.fork([:version])

        expect(forked).to be_success
        expect(forked._called).to eq([])
      end

      it "skips input keys that are absent" do
        forked = context.fork([:version, :missing])

        expect(forked.to_h).to eq(version: "v1")
      end
    end
  end
end
