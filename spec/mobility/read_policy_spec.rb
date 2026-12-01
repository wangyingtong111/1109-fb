require "spec_helper"

describe "scoped read policy", orm: :none do
  before do
    Mobility.configure do
      plugins do
        backend :hash
        reader
        writer
        fallbacks
        locale_accessors
      end
    end

    stub_const "Article", Class.new.tap { |klass| klass.extend Mobility }
    Article.translates :title, fallbacks: { fr: :en, de: :en }
  end

  let(:article) do
    Article.new.tap do |record|
      Mobility.with_locale(:en) { record.title = "en-title" }
      Mobility.with_locale(:de) { record.title = "de-title" }
    end
  end

  it "falls back normally, goes strict, and restores after a raised inner scope" do
    readings = []

    Mobility.with_locale(:fr) do
      readings << article.title

      Mobility.with_locale(:fr, fallback: false) do
        readings << article.title
        readings << article.title(locale: :de)

        begin
          Mobility.with_locale(:de) { raise "boom" }
        rescue StandardError
          nil
        end
      end

      readings << article.title
    end

    expect(readings).to eq(["en-title", nil, "de-title", "en-title"])
  end

  it "keeps policy changes isolated to the current thread" do
    observed = Mobility.with_locale(:fr, fallback: false) do
      Thread.new do
        [Mobility.locale, Mobility.fallback, article.title]
      end.value
    end

    expect(observed).to eq([:en, true, "en-title"])
  end

  it "respects an explicit fallback option inside a strict scope" do
    Mobility.with_locale(:fr, fallback: false) do
      expect(article.title(fallback: :de)).to eq("de-title")
      expect(article.title(fallback: false)).to be_nil
      expect(article.title(fallback: true)).to eq("en-title")
    end
  end

  it "keeps explicit-locale access semantics regardless of policy" do
    Mobility.with_locale(:fr, fallback: false) do
      expect(article.title(locale: :de)).to eq("de-title")
      expect(article.title_de).to eq("de-title")
    end
  end

  it "does not require shared configuration across legacy fields" do
    stub_const "LegacyArticle", Class.new.tap { |klass| klass.extend Mobility }
    LegacyArticle.translates :title, fallbacks: false

    record = LegacyArticle.new
    Mobility.with_locale(:en) { record.title = "en-title" }

    Mobility.with_locale(:fr, fallback: false) do
      expect(record.title).to be_nil
    end
    Mobility.with_locale(:fr) do
      expect(record.title).to be_nil
    end
  end
end
