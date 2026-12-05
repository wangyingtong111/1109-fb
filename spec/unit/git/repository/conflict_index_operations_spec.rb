# frozen_string_literal: true

require 'spec_helper'
require 'git/repository'
require 'git/repository/status_operations'

RSpec.describe Git::Repository::StatusOperations do
  let(:execution_context) do
    instance_double(Git::ExecutionContext::Repository, git_index_file: nil)
  end
  let(:described_instance) { Git::Repository.new(execution_context: execution_context) }

  let(:ls_files_command) { instance_double(Git::Commands::LsFiles) }

  let(:sha1) { 'daf2ffb1ff4a305fd3df5a94a92af37147c68f5c' }
  let(:sha2) { '36120c31fe6f51da48c4986e0bfebf6d82f3be9d' }
  let(:sha3) { '83f1c97484468f8cb46d06dec52855a43b503e0d' }

  def fingerprint(signatures)
    klass = Git::Repository::StatusOperations.const_get(:Private).const_get(:IndexFingerprint)
    klass.new(signatures)
  end

  before do
    allow(Git::Commands::LsFiles).to receive(:new).with(execution_context).and_return(ls_files_command)
    # Keep the coherent-read check deterministic: the fingerprint is identical
    # before and after the command unless a test explicitly changes it.
    stable = fingerprint([['index', 100, 1]])
    allow(described_instance).to receive(:index_fingerprint).and_return(stable)
  end

  describe '#conflict_index' do
    subject(:result) { described_instance.conflict_index('base.txt') }

    context 'with a three-way content conflict' do
      let(:stdout) do
        "100644 #{sha1} 1\tbase.txt\0" \
          "100644 #{sha2} 2\tbase.txt\0" \
          "100644 #{sha3} 3\tbase.txt\0"
      end

      before do
        allow(ls_files_command).to receive(:call).with(unmerged: true, z: true)
                                                  .and_return(command_result(stdout))
      end

      it 'reads the index through git ls-files --unmerged -z' do
        expect(ls_files_command).to receive(:call).with(unmerged: true, z: true)
                                                  .and_return(command_result(stdout))
        result
      end

      it 'groups the three stages by role with their mode and object name' do
        expect(result).to be_a(Git::ConflictIndexInfo)
        expect(result.path).to eq('base.txt')
        expect(result.base).to have_attributes(stage: 1, mode: '100644', sha: sha1)
        expect(result.ours).to have_attributes(stage: 2, mode: '100644', sha: sha2)
        expect(result.theirs).to have_attributes(stage: 3, mode: '100644', sha: sha3)
        expect(result.missing_sides).to eq([])
      end

      it 'exposes the captured index generation on the snapshot' do
        expected = described_instance.index_fingerprint.generation
        expect(result.index_generation).to eq(expected)
      end
    end

    context 'with an executable mode change on one side' do
      let(:stdout) do
        "100644 #{sha1} 1\trun.sh\0" \
          "100755 #{sha2} 2\trun.sh\0" \
          "100644 #{sha3} 3\trun.sh\0"
      end

      before do
        allow(ls_files_command).to receive(:call).with(unmerged: true, z: true)
                                                  .and_return(command_result(stdout))
      end

      it 'records the differing mode per side' do
        conflict = described_instance.conflict_index('run.sh')

        expect(conflict.base.mode).to eq('100644')
        expect(conflict.ours.mode).to eq('100755')
        expect(conflict.theirs.mode).to eq('100644')
      end
    end

    context 'with a modify/delete conflict missing the current-branch side' do
      let(:stdout) do
        "100644 #{sha1} 1\tmod.txt\0" \
          "100644 #{sha3} 3\tmod.txt\0"
      end

      before do
        allow(ls_files_command).to receive(:call).with(unmerged: true, z: true)
                                                  .and_return(command_result(stdout))
      end

      it 'leaves the deleted side nil and names it in missing_sides' do
        conflict = described_instance.conflict_index('mod.txt')

        expect(conflict.ours).to be_nil
        expect(conflict.base).not_to be_nil
        expect(conflict.theirs).not_to be_nil
        expect(conflict.missing_sides).to eq([:ours])
      end
    end

    context 'when the requested path has no unmerged entry' do
      before do
        allow(ls_files_command).to receive(:call).with(unmerged: true, z: true)
                                                  .and_return(command_result("100644 #{sha1} 1\tother.txt\0"))
      end

      it 'raises UnexpectedResultError rather than returning an empty snapshot' do
        expect { described_instance.conflict_index('base.txt') }
          .to raise_error(Git::UnexpectedResultError, /no unmerged index entry for "base\.txt"/)
      end
    end

    context 'when the index changes while it is being read' do
      before do
        allow(ls_files_command).to receive(:call).with(unmerged: true, z: true)
                                                  .and_return(command_result("100644 #{sha1} 1\tbase.txt\0"))
      end

      it 'retries when the fingerprint differs and succeeds on the stable read' do
        changed = fingerprint([['index', 200, 2]])
        stable = fingerprint([['index', 100, 1]])
        call_count = 0
        allow(described_instance).to receive(:index_fingerprint) do
          call_count += 1
          # before(1)=stable, after(2)=changed -> retry; before(3)=stable, after(4)=stable
          call_count <= 2 ? (call_count == 1 ? stable : changed) : stable
        end

        expect(ls_files_command).to receive(:call).twice
        expect(described_instance.conflict_index('base.txt').base.sha).to eq(sha1)
      end

      it 'raises a retryable UnexpectedResultError when the index never stabilizes' do
        stable = fingerprint([['index', 100, 1]])
        changed = fingerprint([['index', 200, 2]])
        allow(described_instance).to receive(:index_fingerprint).and_return(stable, changed, stable, changed)

        expect { described_instance.conflict_index('base.txt') }
          .to raise_error(Git::UnexpectedResultError, /index changed while reading/)
      end
    end
  end

  describe '#conflict_index_blob' do
    let(:cat_file_command) { instance_double(Git::Commands::CatFile::Raw) }
    let(:stdout) do
      "100644 #{sha1} 1\tmod.txt\0" \
        "100644 #{sha3} 3\tmod.txt\0"
    end

    before do
      allow(Git::Commands::CatFile::Raw).to receive(:new).with(execution_context).and_return(cat_file_command)
      allow(ls_files_command).to receive(:call).with(unmerged: true, z: true)
                                                .and_return(command_result(stdout))
    end

    it 'reads the blob recorded for the requested present side' do
      expect(cat_file_command).to receive(:call).with(sha3, e: true).and_return(command_result)
      expect(cat_file_command).to receive(:call).with(sha3, p: true)
                                                .and_return(command_result("theirs content\n"))

      expect(described_instance.conflict_index_blob('mod.txt', :theirs)).to eq("theirs content\n")
    end

    it 'returns nil for a side that has no index entry without reading an object' do
      expect(cat_file_command).not_to receive(:call)

      expect(described_instance.conflict_index_blob('mod.txt', :ours)).to be_nil
    end

    it 'raises ArgumentError for an unknown side' do
      expect { described_instance.conflict_index_blob('mod.txt', :head) }
        .to raise_error(ArgumentError, /unknown conflict side/)
    end

    it 'raises ObjectMissingError when the recorded blob cannot be read' do
      expect(cat_file_command).to receive(:call).with(sha3, e: true)
                                                .and_raise(Git::FailedError.new(command_result('', exitstatus: 1)))

      expect { described_instance.conflict_index_blob('mod.txt', :theirs) }
        .to raise_error(Git::ObjectMissingError) { |error| expect(error.sha).to eq(sha3) }
    end

    it 'propagates other cat-file failures as FailedError' do
      failure = Git::FailedError.new(command_result('', stderr: 'fatal', exitstatus: 128))
      expect(cat_file_command).to receive(:call).with(sha3, e: true).and_raise(failure)

      expect { described_instance.conflict_index_blob('mod.txt', :theirs) }.to raise_error(Git::FailedError)
    end
  end
end



