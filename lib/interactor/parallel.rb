require "interactor/parallel/conflict_error"
require "interactor/parallel/scheduler"

module Interactor
  # Public: Interactor::Parallel provides isolated, independently computed
  # branches that are merged back into the organizer's current context.
  #
  # Every branch receives its own forked Interactor::Context containing only
  # the declared input keys (deep duplicated), so a branch can never observe
  # another branch's uncommitted intermediate state. After every branch
  # succeeds, the declared output keys are merged into the shared context.
  # Conflicting values for the same key raise an Interactor::Parallel::
  # ConflictError before the surrounding organizer proceeds, and the branches'
  # business side effects are rolled back.
  #
  # Examples
  #
  #   class ReviewApplication
  #     include Interactor::Parallel
  #
  #     branch :source_review,
  #            inputs: [:application],
  #            outputs: [:source_checks],
  #            organize: [VerifySources]
  #
  #     branch :material_list,
  #            inputs: [:application],
  #            outputs: [:materials],
  #            organize: [CompileMaterials]
  #   end
  module Parallel
    # Internal: Marker module that carries branch scheduling metadata on a
    # forked context without adding entries to its value table.
    module BranchMetadata
      attr_accessor :_parallel_branch_name, :_parallel_scheduler
    end

    # Internal: Marker module that lets a scheduler be attached to a shared
    # context without adding an entry to its value table.
    module GroupMetadata
      attr_accessor :_parallel_scheduler
    end

    # Internal: Value object describing a single declared branch.
    Branch = Struct.new(:name, :inputs, :outputs, :interactors, keyword_init: true)

    # Public: Wait at a controllable scheduling gate. This is the mechanism by
    # which tests interleave branch execution deterministically. Because each
    # branch owns an isolated context, waiting here never exposes another
    # branch's uncommitted state.
    #
    # context - The branch's forked Interactor::Context.
    # gate    - The Symbol name of the gate declared in the Scheduler.
    #
    # Returns nothing.
    def self.await(context, gate)
      scheduler = context.respond_to?(:_parallel_scheduler) ? context._parallel_scheduler : nil
      scheduler&.await(gate, context._parallel_branch_name)
    end

    # Public: Attach a deterministic Scheduler to a shared context before
    # invoking a parallel group. The scheduler is stored as context metadata,
    # so it never appears as a business field in the context's value table.
    #
    # context   - The shared Interactor::Context passed to the group.
    # scheduler - An Interactor::Parallel::Scheduler describing gate order.
    #
    # Returns the given context.
    def self.with_scheduler(context, scheduler)
      context.extend(GroupMetadata) unless context.is_a?(GroupMetadata)
      context._parallel_scheduler = scheduler
      context
    end

    # Internal: Install Interactor::Parallel's behavior in the given class.
    def self.included(base)
      base.class_eval do
        include Interactor

        extend ClassMethods
        include InstanceMethods
      end
    end

    # Internal: Interactor::Parallel class methods.
    module ClassMethods
      # Public: Declare a parallel branch.
      #
      # name        - The Symbol name of the branch, used in conflict reports.
      # inputs:     - An Array of Symbol context keys copied into the branch's
      #               isolated, deep-duplicated context.
      # outputs:    - An Array of Symbol context keys merged back into the
      #               shared context after every branch succeeds.
      # organize:   - An Interactor class or Array of Interactor classes run
      #               in order within the branch's isolated context.
      #
      # Returns nothing.
      def branch(name, inputs:, outputs:, organize:)
        branches << Branch.new(
          name: name.to_sym,
          inputs: Array(inputs).map(&:to_sym),
          outputs: Array(outputs).map(&:to_sym),
          interactors: Array(organize).flatten
        )
      end

      # Internal: The declared branches in declaration order.
      #
      # Returns an Array of Branch structs.
      def branches
        @branches ||= []
      end

      # Public: Optionally declare the order in which successful branches are
      # merged. By default branches merge in declaration order. This only
      # affects merge ordering; it does not change branch execution.
      #
      # names - Zero or more Symbol branch names, or an Array of them.
      #
      # Returns nothing.
      def merge_order(*names)
        @merge_order = names.flatten.map(&:to_sym)
      end

      # Internal: The branches in merge order.
      #
      # Returns an Array of Branch structs.
      def branches_for_merge
        ordered = (@merge_order || branches.map(&:name)).map { |name|
          branches.find { |branch| branch.name == name }
        }.compact
        ordered + branches.reject { |branch| ordered.include?(branch) }
      end
    end

    # Internal: Interactor::Parallel instance methods.
    module InstanceMethods
      # Internal: Run every branch against an isolated forked context, then
      # merge the declared outputs into the shared context.
      #
      # Returns nothing.
      def call
        results = run_branches
        merge_results(results)
      end

      private

      # Internal: Build the scheduler controlling branch interleaving. A
      # scheduler may be supplied through the context metadata for
      # deterministic tests; otherwise branches run without blocking gates.
      #
      # Returns an Interactor::Parallel::Scheduler.
      def scheduler
        @scheduler ||=
          if context.respond_to?(:_parallel_scheduler) && context._parallel_scheduler
            context._parallel_scheduler
          else
            Scheduler.new
          end
      end

      # Internal: Execute each branch in its own thread against an isolated
      # forked context.
      #
      # Returns an Array of result Hashes in declaration order.
      def run_branches
        threads = self.class.branches.map { |branch|
          Thread.new(branch) do |current|
            Thread.current.report_on_exception = false
            Thread.current[:_parallel_result] = execute_branch(current)
          end
        }
        threads.each(&:join)
        threads.map { |thread| thread[:_parallel_result] }
      end

      # Internal: Fork the shared context for a branch, attach scheduling
      # metadata, run the branch interactors, and report the outcome.
      #
      # branch - The Branch struct to execute.
      #
      # Returns a Hash describing the branch outcome.
      def execute_branch(branch)
        branch_context = build_branch_context(branch)
        begin
          branch.interactors.each { |interactor| interactor.call!(branch_context) }
          { branch: branch, context: branch_context, status: :success }
        rescue StandardError => error
          { branch: branch, context: branch_context, status: :failure, error: error }
        end
      end

      # Internal: Create the isolated branch context.
      #
      # branch - The Branch struct whose inputs are copied.
      #
      # Returns an Interactor::Context.
      def build_branch_context(branch)
        context.fork(branch.inputs).tap do |branch_context|
          branch_context.extend(BranchMetadata)
          branch_context._parallel_branch_name = branch.name
          branch_context._parallel_scheduler = scheduler
        end
      end

      # Internal: Merge successful branch outputs, surfacing a locatable
      # conflict when branches disagree on a shared key. Failed branches abort
      # the merge and are rolled back by the surrounding interactor machinery.
      #
      # results - The Array of branch outcome Hashes.
      #
      # Returns nothing.
      def merge_results(results)
        failed = results.find { |result| result[:status] == :failure }
        if failed
          rollback_successful(results)
          context.fail!(failure_payload(failed))
        end

        conflicts = collect_conflicts(results)
        unless conflicts.empty?
          rollback_successful(results)
          raise ConflictError.new(conflicts, context)
        end

        apply_merge(results)
      end

      # Internal: Find every output key whose branch values disagree.
      #
      # results - The Array of successful branch outcome Hashes.
      #
      # Returns an Array of conflict descriptor Hashes.
      def collect_conflicts(results)
        values_by_key = Hash.new { |hash, key| hash[key] = [] }
        self.class.branches_for_merge.each do |branch|
          result = results.find { |entry| entry[:branch] == branch }
          branch.outputs.each do |key|
            next unless result[:context].table.key?(key)
            values_by_key[key] << [branch.name, result[:context][key]]
          end
        end

        values_by_key.each_with_object([]) do |(key, pairs), conflicts|
          distinct = pairs.map { |_name, value| value }.uniq
          next if distinct.length <= 1
          conflicts << { key: key, group: self, values: pairs }
        end
      end

      # Internal: Write the declared outputs into the shared context and splice
      # each branch's called interactors into the parent rollback chain.
      #
      # results - The Array of successful branch outcome Hashes.
      #
      # Returns nothing.
      def apply_merge(results)
        self.class.branches_for_merge.each do |branch|
          result = results.find { |entry| entry[:branch] == branch }
          branch.outputs.each do |key|
            next unless result[:context].table.key?(key)
            context[key] = result[:context][key]
          end
          context._called.concat(result[:context]._called)
        end
      end

      # Internal: Build the payload used to fail the shared context when a
      # branch fails. The failed branch's context values are propagated, while
      # internal bookkeeping keys are excluded. A fresh Failure is raised on the
      # shared context rather than re-raising the branch thread's exception, so
      # failure handling stays on the organizer's execution path.
      #
      # failed - The failing branch's outcome Hash.
      #
      # Returns a Hash of context values to merge before failing.
      def failure_payload(failed)
        failed[:context].to_h.reject { |key, _| key == :_called }
      end

      # Internal: Roll back successful branches when a merge conflict prevents
      # the group from committing. This mirrors the context's reverse-order
      # rollback without touching the shared context.
      #
      # results - The Array of branch outcome Hashes.
      #
      # Returns nothing.
      def rollback_successful(results)
        merge_order = self.class.branches_for_merge
        merge_order.reverse_each do |branch|
          result = results.find { |entry| entry[:branch] == branch }
          next unless result && result[:status] == :success
          result[:context]._called.reverse_each(&:rollback)
        end
      end
    end
  end
end
