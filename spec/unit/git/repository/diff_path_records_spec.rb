# frozen_string_literal: true

require 'spec_helper'
require 'git/repository'
require 'git/repository/diffing'

RSpec.describe Git::Repository::Diffing do
  let(:execution_context) { instance_double(Git::ExecutionContext::Repository) }
  let(:repository) { Git::Repository.new(execution_context: execution_context) }
  let(:diff_command) { instance_double(Git::Commands::Diff) }
  let(:raw_output) do
    <<~RAW
      :100644 100644 1111111 2222222 R100\tlib/part\ttools/part
      :100644 100644 3333333 4444444 M\tlib/other.rb
      :100644 100644 5555555 6666666 M\tunrelated/change.rb
      :000000 100644 0000000 7777777 A\tlib/new.rb
      :100644 000000 8888888 0000000 D\tlib/gone.rb
      :100644 100644 9999999 aaaaaaa R090\tlib/project part\ttools/project part
    RAW
  end
  let(:command_result) { instance_double(Git::CommandLine::Result, stdout: raw_output) }

  before do
    allow(Git::Commands::Diff).to receive(:new).with(execution_context).and_return(diff_command)
    allow(diff_command).to receive(:call).and_return(command_result)
  end

  describe '#diff_path_records' do
    it 'requests rename-aware raw output without a display pathspec' do
      expect(diff_command).to receive(:call).with(
        'previous', 'HEAD',
        raw: true,
        find_renames: true,
        src_prefix: 'a/',
        dst_prefix: 'b/'
      ).and_return(command_result)

      repository.diff_path_records('previous', 'HEAD')
    end

    it 'returns both endpoints and statuses for every matched record' do
      records = repository.diff_path_records('previous', 'HEAD')

      expect(records.map(&:to_a)).to eq(
        [
          ['lib/part', 'tools/part', 'R'],
          ['lib/other.rb', 'lib/other.rb', 'M'],
          ['unrelated/change.rb', 'unrelated/change.rb', 'M'],
          [nil, 'lib/new.rb', 'A'],
          ['lib/gone.rb', nil, 'D'],
          ['lib/project part', 'tools/project part', 'R']
        ]
      )
      expect(records.first).to have_attributes(similarity: 100, raw_status: 'R100')
    end

    context 'when filtering by the old module directory' do
      it 'keeps a cross-directory rename once and includes local changes' do
        records = repository.diff_path_records('previous', 'HEAD', path_limiter: 'lib')

        expect(records.map(&:to_a)).to eq(
          [
            ['lib/part', 'tools/part', 'R'],
            ['lib/other.rb', 'lib/other.rb', 'M'],
            [nil, 'lib/new.rb', 'A'],
            ['lib/gone.rb', nil, 'D'],
            ['lib/project part', 'tools/project part', 'R']
          ]
        )
      end
    end

    context 'when filtering by the new module directory' do
      it 'uses the same paired rename records from the destination side' do
        records = repository.diff_path_records('previous', 'HEAD', path_limiter: 'tools/')

        expect(records.map(&:to_a)).to eq(
          [
            ['lib/part', 'tools/part', 'R'],
            ['lib/project part', 'tools/project part', 'R']
          ]
        )
      end
    end

    it 'accepts an array of path scopes' do
      records = repository.diff_path_records('previous', 'HEAD', path_limiter: %w[docs/ tools/])

      expect(records.map(&:to_a)).to eq(
        [
          ['lib/part', 'tools/part', 'R'],
          ['lib/project part', 'tools/project part', 'R']
        ]
      )
    end

    it 'passes --cached for the staged comparison layer while pairing the full stream' do
      expect(diff_command).to receive(:call).with(
        'HEAD',
        raw: true,
        find_renames: true,
        src_prefix: 'a/',
        dst_prefix: 'b/',
        cached: true
      ).and_return(command_result)

      records = repository.diff_path_records('HEAD', nil, cached: true, path_limiter: 'tools')
      expect(records.map(&:old_path)).to eq(['lib/part', 'lib/project part'])
    end

    it 'passes no refs for the index-to-working-tree layer' do
      expect(diff_command).to receive(:call).with(
        raw: true,
        find_renames: true,
        src_prefix: 'a/',
        dst_prefix: 'b/'
      ).and_return(command_result)

      records = repository.diff_path_records(nil, nil, path_limiter: 'tools')
      expect(records.map(&:new_path)).to eq(['tools/part', 'tools/project part'])
    end

    it 'rejects unsupported options and invalid argument combinations' do
      expect { repository.diff_path_records('HEAD', nil, bogus: true) }
        .to raise_error(ArgumentError, /Unknown options: bogus/)
      expect { repository.diff_path_records(nil, 'HEAD') }
        .to raise_error(ArgumentError, /`from` is nil but `to` is not/)
      expect { repository.diff_path_records('HEAD', nil, path_limiter: 123) }
        .to raise_error(ArgumentError, /path limiter/)
    end
  end

  describe '#diff_path_status record view' do
    it 'keeps the legacy hash mapping and exposes paired records lazily' do
      status = repository.diff_path_status('previous', 'HEAD', path_limiter: 'lib')

      expect(status.to_h).to eq(
        'tools/part' => 'R100',
        'lib/other.rb' => 'M',
        'unrelated/change.rb' => 'M',
        'lib/new.rb' => 'A',
        'lib/gone.rb' => 'D',
        'tools/project part' => 'R090'
      )
      expect(status.records.map(&:to_a)).to eq(
        [
          ['lib/part', 'tools/part', 'R'],
          ['lib/other.rb', 'lib/other.rb', 'M'],
          [nil, 'lib/new.rb', 'A'],
          ['lib/gone.rb', nil, 'D'],
          ['lib/project part', 'tools/project part', 'R']
        ]
      )
      expect(status.each_record.map(&:to_a)).to eq(status.records.map(&:to_a))
    end
  end
end
