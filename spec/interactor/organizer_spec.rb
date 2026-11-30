module Interactor
  describe Organizer do
    include_examples :lint

    let(:organizer) { Class.new.send(:include, Organizer) }

    describe ".organize" do
      let(:interactor2) { double(:interactor2) }
      let(:interactor3) { double(:interactor3) }

      it "sets interactors given class arguments" do
        expect {
          organizer.organize(interactor2, interactor3)
        }.to change {
          organizer.organized
        }.from([]).to([interactor2, interactor3])
      end

      it "sets interactors given an array of classes" do
        expect {
          organizer.organize([interactor2, interactor3])
        }.to change {
          organizer.organized
        }.from([]).to([interactor2, interactor3])
      end
    end

    describe ".organized" do
      it "is empty by default" do
        expect(organizer.organized).to eq([])
      end
    end

    describe ".fallback" do
      let(:interactor2) { double(:interactor2) }
      let(:interactor3) { double(:interactor3) }

      it "wraps each interactor in a fallback" do
        fallbacks = organizer.fallback(interactor2, interactor3)

        expect(fallbacks.length).to eq(2)
        expect(fallbacks.first).to be_a(Interactor::Organizer::Fallback)
        expect(fallbacks.first.interactor).to eq(interactor2)
        expect(fallbacks.last.interactor).to eq(interactor3)
      end

      it "declares organized interactors with a local fallback path" do
        organizer.organize(interactor2, organizer.fallback(interactor3))

        expect(organizer.organized.length).to eq(2)
        expect(organizer.organized.first).to eq(interactor2)
        expect(organizer.organized.last).to be_a(Interactor::Organizer::Fallback)
        expect(organizer.organized.last.interactor).to eq(interactor3)
      end
    end

    describe "#call" do
      let(:instance) { organizer.new }
      let(:context) { double(:context) }
      let(:interactor2) { double(:interactor2) }
      let(:interactor3) { double(:interactor3) }
      let(:interactor4) { double(:interactor4) }

      before do
        allow(instance).to receive(:context) { context }
        allow(organizer).to receive(:organized) {
          [interactor2, interactor3, interactor4]
        }
      end

      it "calls each interactor in order with the context" do
        expect(interactor2).to receive(:call!).once.with(context).ordered
        expect(interactor3).to receive(:call!).once.with(context).ordered
        expect(interactor4).to receive(:call!).once.with(context).ordered

        instance.call
      end

      context "with a fallback interactor" do
        let(:fallback) { Interactor::Organizer::Fallback.new(interactor3) }

        before do
          allow(organizer).to receive(:organized) { [interactor2, fallback] }
        end

        it "invokes the wrapped interactor within a fallback scope" do
          expect(interactor2).to receive(:call!).once.with(context).ordered
          expect(context).to receive(:_begin_fallback).once.with(no_args).ordered
          expect(interactor3).to receive(:call!).once.with(context).ordered
          expect(context).to receive(:_commit_fallback).once.with(no_args).ordered

          instance.call
        end

        it "recovers the context when the wrapped interactor fails" do
          error = Interactor::Failure.new(context)
          allow(context).to receive(:_begin_fallback)
          allow(interactor2).to receive(:call!)
          allow(interactor3).to receive(:call!).and_raise(error)

          expect(context).to receive(:_recover_fallback).once.with(error)

          instance.call
        end
      end
    end
  end
end
