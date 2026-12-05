# frozen_string_literal: true

RSpec.describe YARD::Tags::EffectiveParameterDocumentation do
  before { YARD::Registry.clear }

 # Builds a method object with an explicit signature and a parsed docstring.
  def build_method(namespace, name, params, comments)
    meth = CodeObjects::MethodObject.new(namespace, name)
    meth.parameters = params
    meth.docstring = Docstring.new(comments, meth)
    meth
  end

  def doc_for(meth, param_name)
    described_class.query(meth).find { |p| p.base_name == param_name.to_s }
  end

  # The full chain described in the feature request:
  #   base -> adapt1 -> adapt2 (cycle on :looped) -> final
  let(:namespace) { CodeObjects::ClassObject.new(:root, :Sample) }

  let!(:base) do
    build_method(namespace, :base,
                 [['key:', nil], ['renamed:', nil], ['looped:', nil]],
                 "@param key: base key doc\n" \
                 "@param renamed: base renamed doc\n" \
                 "@param looped: base loop doc")
  end

  let!(:adapt1) do
    build_method(namespace, :adapt1,
                 [['key:', nil], ['renamed:', nil], ['looped:', nil]],
                 "@param renamed: (see #base renamed:)\n" \
                 "@param looped: (see #adapt2 looped:)")
  end

  let!(:adapt2) do
    build_method(namespace, :adapt2,
                 [['key:', nil], ['renamed:', nil], ['looped:', nil]],
                 "@param looped: (see #adapt1 looped:)")
  end

  let!(:final) do
    build_method(namespace, :final,
                 [['key:', nil], ['renamed:', nil], ['looped:', nil]],
                 "@param key: FINAL local key doc\n" \
                 "@param renamed: (see #adapt1 renamed:)\n" \
                 "@param looped: (see #adapt2 looped:)")
  end

  describe ".query" do
    it "returns one entry per parameter in signature order" do
      result = described_class.query(final)
      expect(result.map(&:name)).to eq ['key:', 'renamed:', 'looped:']
      expect(result.map(&:base_name)).to eq %w(key renamed looped)
    end

    it "keeps a locally written description even when a reference exists" do
      key = doc_for(final, :key)
      expect(key.source).to eq :local
      expect(key.local?).to be true
      expect(key.text).to eq "FINAL local key doc"
      expect(key.origins).to eq []
      expect(key.diagnostic).to be_nil
    end

    it "inherits a description through adapters with a full provenance chain" do
      renamed = doc_for(final, :renamed)
      expect(renamed.source).to eq :inherited
      expect(renamed.inherited?).to be true
      expect(renamed.text).to eq "base renamed doc"
      expect(renamed.origins.map(&:method_path)).to eq(
        ['Sample#adapt1', 'Sample#base']
      )
      expect(renamed.origins.map(&:parameter_name)).to eq(
        ['renamed:', 'renamed:']
      )
      expect(renamed.diagnostic).to be_nil
    end

    it "attaches a cycle diagnostic only to the looping parameter" do
      result = described_class.query(final)
      looped = result.find { |p| p.base_name == 'looped' }

      expect(looped.source).to eq :none
      expect(looped.text).to be_nil
      expect(looped.diagnostic).not_to be_nil
      expect(looped.diagnostic.code).to eq :circular_reference
      expect(looped.diagnostic.parameter_name).to eq 'looped'
      expect(looped.origins.map(&:method_path)).to eq(
        ['Sample#adapt2', 'Sample#adapt1', 'Sample#adapt2']
      )

      others = result.reject { |p| p.base_name == 'looped' }
      expect(others).to all(have_attributes(diagnostic: nil))
      expect(others.map(&:text)).to eq(
        ['FINAL local key doc', 'base renamed doc']
      )
    end

    it "reports inherited parameter kinds" do
      result = described_class.query(final)
      expect(result.map(&:kind)).to eq(
        [:keyword, :keyword, :keyword]
      )
    end
  end

  describe "explicit renaming" do
    it "maps an upstream parameter to a different local name" do
      build_method(namespace, :source, [['amount', nil]],
                   "@param amount the amount doc")
      target = build_method(namespace, :target, [['total', nil]],
                            "@param total (see #source amount)")

      total = doc_for(target, :total)
      expect(total.text).to eq "the amount doc"
      expect(total.source).to eq :inherited
      expect(total.origins.size).to eq 1
      expect(total.origins.first.method_path).to eq "Sample#source"
      expect(total.origins.first.parameter_name).to eq "amount"
      expect(total.origins.first.local_name).to eq "total"
      expect(total.origins.first.to_s).to eq "Sample#source#amount (as total)"
    end
  end

  describe "diagnostics" do
    it "returns a target_not_found diagnostic when the referenced method is absent" do
      meth = build_method(namespace, :missing, [['x', nil]],
                          "@param x (see #nope y)")
      param = doc_for(meth, :x)
      expect(param.diagnostic.code).to eq :target_not_found
      expect(param.diagnostic.parameter_name).to eq 'x'
      expect(param.text).to be_nil
    end

    it "returns a parameter_not_found diagnostic for an unknown upstream parameter" do
      build_method(namespace, :owner, [['present', nil]],
                   "@param present present doc")
      meth = build_method(namespace, :ghost, [['x', nil]],
                          "@param x (see #owner absent)")
      param = doc_for(meth, :x)
      expect(param.diagnostic.code).to eq :parameter_not_found
      expect(param.diagnostic.message).to include("Sample#owner")
      expect(param.diagnostic.message).to include("absent")
    end

    it "returns a kind_mismatch diagnostic for incompatible parameter kinds" do
      build_method(namespace, :kw_owner, [['flag:', nil]],
                   "@param flag: flag doc")
      meth = build_method(namespace, :positional, [['flag', nil]],
                          "@param flag (see #kw_owner flag:)")
      param = doc_for(meth, :flag)
      expect(param.diagnostic.code).to eq :kind_mismatch
      expect(param.diagnostic.message).to include("required")
      expect(param.diagnostic.message).to include("keyword")
    end

    it "still delivers the other parameters when one parameter fails" do
      build_method(namespace, :mixed_owner, [['good', nil]],
                   "@param good good doc")
      meth = build_method(namespace, :mixed,
                          [['good', nil], ['bad', nil]],
                          "@param good (see #mixed_owner good)\n" \
                          "@param bad (see #nowhere gone)")
      result = described_class.query(meth).map { |p| [p.base_name, p.text, p.diagnostic&.code] }
      expect(result).to eq(
        [
          ['good', 'good doc', nil],
          ['bad', nil, :target_not_found]
        ]
      )
    end
  end

  describe "freshness and order independence" do
    it "picks up upstream text changes while keeping local descriptions" do
      before = doc_for(final, :renamed)
      expect(before.text).to eq "base renamed doc"

      base.docstring.direct_tags(:param).find do |t|
        t.name == 'renamed:'
      end.text = "changed upstream text"

      after = doc_for(final, :renamed)
      expect(after.text).to eq "changed upstream text"
      expect(doc_for(final, :key).text).to eq "FINAL local key doc"
    end

    it "assigns the same ownership regardless of query order" do
      orders = [
        [base, adapt1, adapt2, final],
        [final, adapt2, adapt1, base],
        [adapt2, base, final, adapt1]
      ]

      signatures = orders.map do |order|
        order.each_with_object({}) do |meth, memo|
          memo[meth.name.to_s] =
            described_class.query(meth).map do |p|
              [p.base_name, p.source, p.diagnostic&.code,
               p.origins.map(&:to_s)]
            end
        end
      end

      expect(signatures.uniq.size).to eq 1
    end
  end

  describe "non-mutation" do
    it "does not write mappings or cycle handling into shared tag objects" do
      base_tag = base.docstring.direct_tags(:param).find { |t| t.name == 'renamed:' }
      expect(base_tag).not_to respond_to(:owner)

      described_class.query(final)
      described_class.query(adapt2)

      expect(base_tag).not_to respond_to(:owner)
      expect(base.docstring.direct_tags(:param).map(&:name)).to eq(
        ['key:', 'renamed:', 'looped:']
      )
      expect(final.docstring.ref_tags.map { |r| [r.name, r.source_name] }).to eq(
        [
          ['renamed:', 'renamed:'],
          ['looped:', 'looped:']
        ]
      )
    end

    it "leaves the raw ref tag list of a cyclic object intact" do
      expect { described_class.query(final) }.not_to(
        change { adapt1.docstring.ref_tags.size }
      )
      expect(adapt1.docstring.ref_tags.size).to eq 2
      expect(adapt2.docstring.ref_tags.size).to eq 1
    end
  end

  describe "parameter kinds" do
    it "classifies positional, keyword, splat and block parameters" do
      meth = build_method(namespace, :kinds,
                          [['req', nil], ['opt', '1'], ['kw:', nil],
                           ['okw:', '2'], ['*args', nil], ['**opts', nil],
                           ['&blk', nil]],
                          "")
      kinds = described_class.query(meth).map { |p| [p.base_name, p.kind] }
      expect(kinds).to eq(
        [
          ['req', :required],
          ['opt', :optional],
          ['kw', :keyword],
          ['okw', :optional_keyword],
          ['args', :splat],
          ['opts', :double_splat],
          ['blk', :block]
        ]
      )
    end
  end
end
