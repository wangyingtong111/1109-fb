# frozen_string_literal: true

require 'spec_helper'
require 'fileutils'
require 'git/repository'
require 'git/repository/diffing'

RSpec.describe Git::Repository::Diffing, :integration do
  include_context 'in an empty repository'

  describe 'a committed cross-directory move' do
    before do
      write_file('lib/part', "module Part\n  VERSION = 1\nend\n")
      write_file('lib/other.rb', "module Other\nend\n")
      write_file('unrelated/change.rb', "module Unrelated\nend\n")
      repo.add('.')
      repo.commit('initial')

      FileUtils.mkdir_p(File.join(repo_dir, 'tools'))
      FileUtils.mv(File.join(repo_dir, 'lib/part'), File.join(repo_dir, 'tools/part'))
      write_file('lib/other.rb', "module Other\n  VERSION = 2\nend\n")
      write_file('unrelated/change.rb', "module Unrelated\n  VERSION = 2\nend\n")
      repo.add('.')
      repo.commit('move part from lib to tools')
    end

    let(:base) { repo.rev_parse('HEAD~1').strip }
    let(:head) { repo.rev_parse('HEAD').strip }

    it 'returns the same paired move from either endpoint scope' do
      all_records = repo.diff_path_records(base, head)
      lib_records = repo.diff_path_records(base, head, path_limiter: 'lib')
      tools_records = repo.diff_path_records(base, head, path_limiter: 'tools')
      move = all_records.find(&:renamed?)

      expect(move).to have_attributes(
        old_path: 'lib/part',
        new_path: 'tools/part',
        status: 'R',
        similarity: 100,
        raw_status: 'R100'
      )
      expect(lib_records.find(&:renamed?)).to eq(move)
      expect(tools_records).to eq([move])
      expect(lib_records.map(&:to_a)).to include(
        ['lib/part', 'tools/part', 'R'],
        ['lib/other.rb', 'lib/other.rb', 'M']
      )
      expect(lib_records).not_to include(
        an_object_having_attributes(new_path: 'unrelated/change.rb')
      )
      expect(tools_records).not_to include(
        an_object_having_attributes(old_path: start_with('unrelated/'))
      )
    end

    it 'keeps the legacy path mapping and path-scoped statistics meaningful' do
      diff = repo.diff(base, head).path('lib')

      expect(repo.diff_path_status(base, head, path_limiter: 'lib').to_h).to eq(
        'lib/other.rb' => 'M',
        'lib/part' => 'D'
      )
      expect(diff.name_status).to eq(
        'lib/other.rb' => 'M',
        'lib/part' => 'D'
      )
      expect(diff.path_records.map(&:to_a)).to include(
        ['lib/part', 'tools/part', 'R'],
        ['lib/other.rb', 'lib/other.rb', 'M']
      )
      expect(diff.records.map(&:to_a)).to include(
        ['lib/part', 'tools/part', 'R']
      )
      stats = repo.diff_numstat(base, head, path_limiter: 'lib')[:files]
      expect(stats).to have_key('lib/other.rb')
      expect(stats).not_to have_key('tools/part')
    end
  end

  describe 'staged, unstaged, and committed comparison layers' do
    let(:body) { (1..20).map { |line| "sample #{line}\n" }.join }
    let(:base) { repo.rev_parse('HEAD').strip }

    before do
      write_file('lib/project part', body)
      write_file('other-dir/project part', "same name original\n")
      repo.add('.')
      repo.commit('start')

      FileUtils.mkdir_p(File.join(repo_dir, 'tools'))
      FileUtils.mv(File.join(repo_dir, 'lib/project part'), File.join(repo_dir, 'tools/project part'))
      repo.add('.')

      write_file('tools/project part', "#{body}unstaged new location edit\n")
      write_file('other-dir/project part', "same name worktree edit\n")
    end

    it 'reports the staged spaced-filename move from either directory scope' do
      staged_lib = repo.diff_path_records('HEAD', nil, cached: true, path_limiter: 'lib')
      staged_tools = repo.diff_path_records('HEAD', nil, cached: true, path_limiter: 'tools')
      move = staged_lib.first

      expect(move.to_a).to eq(['lib/project part', 'tools/project part', 'R'])
      expect(move).to have_attributes(similarity: 100, raw_status: 'R100')
      expect(staged_tools.first).to eq(move)
      expect(staged_lib).to eq(staged_tools)
    end

    it 'reports unstaged worktree edits as modifications without inventing a rename' do
      tools = repo.diff_path_records(nil, nil, path_limiter: 'tools')
      other_directory = repo.diff_path_records(nil, nil, path_limiter: 'other-dir')
      lib = repo.diff_path_records(nil, nil, path_limiter: 'lib')

      expect(tools.map(&:to_a)).to eq([['tools/project part', 'tools/project part', 'M']])
      expect(other_directory.map(&:to_a)).to eq(
        [['other-dir/project part', 'other-dir/project part', 'M']]
      )
      expect(lib).to be_empty
      expect(repo.diff_path_status(nil, nil, path_limiter: 'tools').to_h).to eq(
        'tools/project part' => 'M'
      )
      expect(repo.diff_numstat(nil, nil, path_limiter: 'tools')[:files]).to have_key(
        'tools/project part'
      )
    end

    it 'uses the committed comparison layer after the layered edits are committed' do
      expect(repo.diff_path_records(base, 'HEAD')).to eq([])

      repo.add('.')
      repo.commit('layered edits')
      head = repo.rev_parse('HEAD').strip
      committed = repo.diff_path_records(base, head)
      move = committed.find(&:renamed?)

      expect(move).to have_attributes(
        old_path: 'lib/project part',
        new_path: 'tools/project part',
        status: 'R'
      )
      expect(move.similarity).to be_between(1, 99)
      expect(repo.diff_path_records(base, head, path_limiter: 'lib')).to include(move)
      expect(repo.diff_path_records(base, head, path_limiter: 'tools')).to include(move)
      expect(committed).to include(
        an_object_having_attributes(
          old_path: 'other-dir/project part',
          new_path: 'other-dir/project part',
          status: 'M'
        )
      )
    end
  end
end
