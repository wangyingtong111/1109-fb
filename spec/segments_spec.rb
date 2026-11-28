require 'spec_helper'

describe PragmaticTokenizer do
  context 'Tokenizing annotated segments' do
    it 'splits a French fragment and keeps an English contraction' do
      pt = PragmaticTokenizer::Tokenizer.new(language: :en)
      segments = [
        { text: "l'amour ", language: :fr },
        { text: "can't",    language: :en }
      ]
      expect(pt.tokenize(segments)).to eq(["l'", "amour", "can't"])
    end

    it 'recognizes words, quotes and URLs across four segment boundaries' do
      pt = PragmaticTokenizer::Tokenizer.new(language: :en)
      segments = [
        { text: 'l',              language: :fr },
        { text: "'amour "                        },
        { text: "'can't' https:", language: :en },
        { text: '//a.test'                       }
      ]
      expect(pt.tokenize(segments)).to eq(["l'", "amour", "'", "can't", "'", "https://a.test"])
    end

    it 'applies the apostrophe rules of the language at the word\'s first character' do
      pt = PragmaticTokenizer::Tokenizer.new(language: :en)
      segments = [
        { text: 'j',    language: :fr },
        { text: "'aime"              }
      ]
      expect(pt.tokenize(segments)).to eq(["j'", "aime"])
    end

    it 'falls back to the main language for segments without an annotation' do
      pt = PragmaticTokenizer::Tokenizer.new(language: :fr)
      expect(pt.tokenize([{ text: "l'amour" }])).to eq(["l'", "amour"])
    end

    it 'accepts plain strings as segments without a language annotation' do
      pt = PragmaticTokenizer::Tokenizer.new(language: :en)
      expect(pt.tokenize(['hello ', { text: 'world', language: :fr }])).to eq(%w[hello world])
    end

    it 'returns an empty array for an empty segments array' do
      pt = PragmaticTokenizer::Tokenizer.new(language: :en)
      expect(pt.tokenize([])).to eq([])
    end

    it 'raises an error for a segment without text' do
      pt = PragmaticTokenizer::Tokenizer.new(language: :en)
      expect { pt.tokenize([{ language: :en }]) }.to raise_error
    end

    it 'keeps the main language and filter_languages semantics for plain strings' do
      pt = PragmaticTokenizer::Tokenizer.new(
          language:         'en',
          remove_stop_words: true,
          filter_languages:  [:fr]
      )
      expect(pt.tokenize("est can't hello")).to eq([])
      expect(pt.tokenize([{ text: 'est ', language: :fr }, { text: "can't hello" }])).to eq([])
    end
  end
end
