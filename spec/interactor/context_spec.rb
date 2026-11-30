module Interactor
  describe Context do
    describe ".build" do
      it "converts the given hash to a context" do
        context = Context.build(foo: "bar")

        expect(context).to be_a(Context)
        expect(context.foo).to eq("bar")
      end

      it "builds an empty context if no hash is given" do
        context = Context.build

        expect(context).to be_a(Context)
        expect(context.send(:table)).to eq({})
      end

      it "doesn't affect the original hash" do
        hash = {foo: "bar"}
        context = Context.build(hash)

        expect(context).to be_a(Context)
        expect {
          context.foo = "baz"
        }.not_to change {
          hash[:foo]
        }
      end

      it "preserves an already built context" do
        context1 = Context.build(foo: "bar")
        context2 = Context.build(context1)

        expect(context2).to be_a(Context)
        expect {
          context2.foo = "baz"
        }.to change {
          context1.foo
        }.from("bar").to("baz")
      end
    end

    describe "#success?" do
      let(:context) { Context.build }

      it "is true by default" do
        expect(context.success?).to eq(true)
      end
    end

    describe "#failure?" do
      let(:context) { Context.build }

      it "is false by default" do
        expect(context.failure?).to eq(false)
      end
    end

    describe "#fail!" do
      let(:context) { Context.build(foo: "bar") }

      it "sets success to false" do
        expect {
          begin
            context.fail!
          rescue
            nil
          end
        }.to change {
          context.success?
        }.from(true).to(false)
      end

      it "sets failure to true" do
        expect {
          begin
            context.fail!
          rescue
            nil
          end
        }.to change {
          context.failure?
        }.from(false).to(true)
      end

      it "preserves failure" do
        begin
          context.fail!
        rescue
          nil
        end

        expect {
          begin
            context.fail!
          rescue
            nil
          end
        }.not_to change {
          context.failure?
        }
      end

      it "preserves the context" do
        expect {
          begin
            context.fail!
          rescue
            nil
          end
        }.not_to change {
          context.foo
        }
      end

      it "updates the context" do
        expect {
          begin
            context.fail!(foo: "baz")
          rescue
            nil
          end
        }.to change {
          context.foo
        }.from("bar").to("baz")
      end

      it "updates the context with a string key" do
        expect {
          begin
            context.fail!("foo" => "baz")
          rescue
            nil
          end
        }.to change {
          context.foo
        }.from("bar").to("baz")
      end

      it "raises failure" do
        expect {
          context.fail!
        }.to raise_error(Failure)
      end

      it "makes the context available from the failure" do
        begin
          context.fail!
        rescue Failure => error
          expect(error.context).to eq(context)
        end
      end
    end

    describe "#called!" do
      let(:context) { Context.build }
      let(:instance1) { double(:instance1) }
      let(:instance2) { double(:instance2) }

      it "appends to the internal list of called instances" do
        expect {
          context.called!(instance1)
          context.called!(instance2)
        }.to change {
          context._called
        }.from([]).to([instance1, instance2])
      end
    end

    describe "#rollback!" do
      let(:context) { Context.build }
      let(:instance1) { double(:instance1) }
      let(:instance2) { double(:instance2) }

      before do
        allow(context).to receive(:_called) { [instance1, instance2] }
      end

      it "rolls back each instance in reverse order" do
        expect(instance2).to receive(:rollback).once.with(no_args).ordered
        expect(instance1).to receive(:rollback).once.with(no_args).ordered

        context.rollback!
      end

      it "ignores subsequent attempts" do
        expect(instance2).to receive(:rollback).once
        expect(instance1).to receive(:rollback).once

        context.rollback!
        context.rollback!
      end
    end

    describe "#_called" do
      let(:context) { Context.build }

      it "is empty by default" do
        expect(context._called).to eq([])
      end
    end

    describe "#fallback_errors" do
      let(:context) { Context.build }

      it "is empty by default" do
        expect(context.fallback_errors).to eq([])
      end
    end

    describe "fallback scopes" do
      let(:context) { Context.build(foo: "bar") }
      let(:instance1) { double(:instance1) }
      let(:instance2) { double(:instance2) }

      it "rolls back only instances called since the scope began" do
        context.called!(instance1)
        context._begin_fallback
        context.called!(instance2)

        expect(instance2).to receive(:rollback).once.with(no_args)
        expect(instance1).not_to receive(:rollback)

        context.rollback!
      end

      it "forgets recovered instances so a later rollback skips them" do
        allow(instance2).to receive(:rollback)
        context.called!(instance1)
        context._begin_fallback
        context.called!(instance2)
        context.rollback!
        context._recover_fallback(Interactor::Failure.new(context))

        expect(instance2).not_to receive(:rollback)
        expect(instance1).to receive(:rollback).once.with(no_args)

        context.rollback!
      end

      it "discards fields set during a recovered scope" do
        context._begin_fallback
        context.baz = "qux"
        context.foo = "changed"
        begin
          context.fail!(error: "boom")
        rescue Interactor::Failure
          nil
        end
        context.rollback!
        context._recover_fallback(Interactor::Failure.new(context))

        expect(context.baz).to be_nil
        expect(context.foo).to eq("bar")
        expect(context.error).to be_nil
        expect(context).to be_success
      end

      it "records the recovered error" do
        error = Interactor::Failure.new(context)
        context._begin_fallback
        context._recover_fallback(error)

        expect(context.fallback_errors).to eq([error])
      end

      it "keeps committed instances tracked for a later rollback" do
        context._begin_fallback
        context.called!(instance2)
        context._commit_fallback

        expect(instance2).to receive(:rollback).once.with(no_args)

        context.rollback!
      end
    end

    describe "#deconstruct_keys" do
      let(:context) { Context.build(foo: :bar) }

      let(:deconstructed) { context.deconstruct_keys([:foo, :success, :failure]) }

      it "deconstructs as hash pattern" do
        expect(deconstructed[:foo]).to eq(:bar)
      end

      it "includes success and failure" do
        expect(deconstructed[:success]).to eq(true)
        expect(deconstructed[:failure]).to eq(false)
      end
    end
  end
end
