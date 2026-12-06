# frozen_string_literal: true

require 'spec_helper'
require 'git/parsers/diff_path_records'

RSpec.describe Git::Parsers::DiffPathRecords do
  describe '.parse' do
    it 'parses paired and one-sided raw entries in output order' do
      output = <<~RAW
        :100644 100644 1111111 2222222 R100\tlib/part\ttools/part
        :100644 100644 3333333 4444444 M\tlib/other.rb
        :000000 100644 0000000 5555555 A\tlib/new.rb
        :100644 000000 6666666 0000000 D\tlib/gone.rb
      RAW

      records = described_class.parse(output)

      expect(records.map(&:to_a)).to eq(
        [
          ['lib/part', 'tools/part', 'R'],
          ['lib/other.rb', 'lib/other.rb', 'M'],
          [nil, 'lib/new.rb', 'A'],
          ['lib/gone.rb', nil, 'D']
        ]
      )
    end

    it 'parses a renamed file with spaces in both paths' do
      output = ":100644 100644 1111111 2222222 R100\tlib/project part\ttools/project part\n"

      record = described_class.parse(output).first

      expect(record.to_a).to eq(['lib/project part', 'tools/project part', 'R'])
      expect(record).to have_attributes(similarity: 100, raw_status: 'R100')
    end

    it 'preserves a non-100 similarity score' do
      output = ":100644 100644 1111111 2222222 R087\tlib/project part\ttools/project part\n"

      record = described_class.parse(output).first

      expect(record).to have_attributes(status: 'R', similarity: 87, raw_status: 'R087')
    end

    it 'unescapes Git-quoted paths' do
      output = <<~RAW
        :100644 100644 1111111 2222222 R090\tlib/project part\ttools/project part
        :100644 100644 3333333 4444444 M\t"caf\\303\\251.rb"
      RAW

      records = described_class.parse(output)

      expect(records.first).to have_attributes(
        old_path: 'lib/project part',
        new_path: 'tools/project part',
        status: 'R',
        similarity: 90,
        raw_status: 'R090'
      )
      expect(records.last.new_path).to eq('café.rb')
    end

    it 'returns an empty array for empty or non-raw output' do
      expect(described_class.parse('')).to eq([])
      expect(described_class.parse("numstat line\nshortstat line\n")).to eq([])
    end
  end

  describe '.parse_line' do
    it 'returns nil for lines that are not raw diff entries' do
      expect(described_class.parse_line('diff --git a/x b/x')).to be_nil
      expect(described_class.parse_line('')).to be_nil
    end
  end
end
