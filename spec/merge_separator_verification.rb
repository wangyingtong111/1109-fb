# frozen_string_literal: true

# Standalone verification for the cross-separator plugin service merge
# described in task 61804. Run from the repository root with the prepared
# Ruby environment, for example (from the repository root):
#
#   ruby spec/merge_separator_verification.rb
#
# It exercises the exact migration scenario (hierarchical worker.stats plus an
# opaque full key containing the same separator), conflict policies, source
# attribution, laziness preservation and the unchanged same-separator prefix
# habit. Exits non-zero if any assertion fails.

$LOAD_PATH.unshift(File.expand_path("../lib", __dir__)) unless $LOAD_PATH.include?(File.expand_path("../lib", __dir__))

require "dry/container"

$failures = []

def check(condition, message)
  if condition
    puts "PASS: #{message}"
  else
    puts "FAIL: #{message}"
    $failures << message
  end
end

def container_with_separator(separator, name = nil)
  klass = Class.new { include Dry::Container::Mixin }
  klass.configure { |config| config.namespace_separator = separator }
  container = klass.new
  container.container_name = name if name
  container
end

# Source plugin A: worker.stats is declared through a two-segment namespace
# using ":" as the source separator.
source_a = container_with_separator(":", "plugin-a")
startup_params = { env: "production", workers: 2 }
factory_calls = 0
source_a.namespace("worker") do
  register("stats", memoize: true) do
    factory_calls += 1
    "worker-stats-#{startup_params[:env]}-#{startup_params[:workers]}"
  end
end

# The same source also registers one complete name that happens to contain
# the separator character; it is an opaque key, not a hierarchy.
source_a.register("worker:legacy.full", "legacy-full-value")

# Another plugin registers a flat full name containing the same character.
source_b = container_with_separator(":", "plugin-b")
source_b.register("worker:stats") { "flat-plugin-value" }

# Receiving table uses a different separator.
target = container_with_separator("-", "receiver-table")
target.merge(source_a)
target.merge(source_b)

puts "target keys: #{target.keys.inspect}"

check(target.key?("worker-stats"), "hierarchical entry resolves under the receiver separator")
check(target.resolve("worker-stats") == "worker-stats-production-2",
      "nested item keeps the original startup parameters/factory result")
check(target.key?("worker:legacy.full"), "opaque full key keeps its original characters")
check(target.resolve("worker:legacy.full") == "legacy-full-value", "opaque full key keeps its value")
check(target.key?("worker:stats"), "other plugin full key keeps its original characters")
check(target.resolve("worker:stats") == "flat-plugin-value", "flat full key keeps its own value")
check(!target.key?("worker-legacy.full"), "no naive split/rejoin artifact is created")
check(target.resolve("worker-stats") == "worker-stats-production-2", "memoized migrated item stays stable")
check(factory_calls == 1, "memoized factory ran once across source and target")

check(target._container["worker-stats"].equal?(source_a._container["worker:stats"]),
      "hierarchical entry moves as the same lazy Item")
check(target._container["worker-stats"].options[:memoize] == true,
      "moved entry retains its registration options")
check(target._container["worker:legacy.full"].equal?(source_a._container["worker:legacy.full"]),
      "opaque entry moves as the same lazy Item")
check(target._container["worker:stats"].equal?(source_b._container["worker:stats"]),
      "second plugin entry moves as the same lazy Item")

check(source_a.resolve("worker:stats") == "worker-stats-production-2",
      "source A still uses its old hierarchical name")
check(source_a.resolve("worker:legacy.full") == "legacy-full-value",
      "source A still uses its old literal name")
check(source_b.resolve("worker:stats") == "flat-plugin-value",
      "source B still uses its old full name")

hierarchical = target.declarations["worker-stats"]
check(hierarchical.hierarchical? && hierarchical.segments == %w[worker stats] &&
      hierarchical.original_key == "worker:stats" && hierarchical.source == "plugin-a",
      "imported hierarchy exposes original declaration, segments and source")

literal = target.declarations["worker:legacy.full"]
check(literal.kind == :literal && literal.segments.nil? &&
      literal.original_key == "worker:legacy.full",
      "opaque declaration is recorded as a literal full key")

# Real collision: default rejection with source-attributed error.
colliding = container_with_separator(":", "plugin-c")
colliding.namespace("worker") { register("stats") { "colliding" } }
before_keys = target.keys.dup
begin
  target.merge(colliding)
  check(false, "default merge rejects a real collision")
rescue Dry::Container::MergeConflictError => error
  puts "---- conflict error ----\n#{error.message}\n------------------------"
  check(error.message.include?('address="worker-stats"'), "conflict error names imported address")
  check(error.message.include?('declaration="worker:stats"'), "conflict error names original declaration")
  check(error.message.include?('source="plugin-c"'), "conflict error attributes incoming source")
  check(error.message.include?('source="plugin-a"'), "conflict error attributes existing source")
  check(error.conflicts.size == 1, "conflict error exposes structured details")
end
check(target.keys == before_keys, "rejected merge leaves the receiver untouched")
check(target.resolve("worker-stats") == "worker-stats-production-2", "existing value survives rejection")

# Explicit keep / overwrite policies.
keeper = container_with_separator(":", "plugin-d")
keeper.namespace("worker") { register("stats") { "keeper" } }
target.merge(keeper, on_conflict: :keep)
check(target.resolve("worker-stats") == "worker-stats-production-2",
      "on_conflict: :keep retains the existing entry")

overwriter = container_with_separator(":", "plugin-e")
overwriter.namespace("worker") { register("stats") { "overwritten" } }
target.merge(overwriter, on_conflict: :overwrite)
check(target.resolve("worker-stats") == "overwritten",
      "on_conflict: :overwrite replaces the existing entry")

# Historical block conflict entry still works.
block_target = container_with_separator(".", "block-table")
block_target.register("key", "left")
block_other = container_with_separator(".")
block_other.register("key") { "right" }
block_target.merge(block_other) { |_key, left, _right| left }
check(block_target.resolve("key") == "left", "block-based conflict resolution still works")

# Ordinary same-separator merge keeps the existing namespace prefix habit.
same_source = container_with_separator(".")
same_source.namespace("one") { register("two", 2) }
same_source.register("flat", "f")
same_target = container_with_separator(".")
same_target.merge(same_source, namespace: "items")
check(same_target.resolve("items.one.two") == 2, "same-separator nested prefix habit preserved")
check(same_target.resolve("items.flat") == "f", "same-separator flat prefix habit preserved")

# Merge and key listing must not eagerly call lazy factories.
lazy_source = Dry::Container.new
lazy_calls = 0
lazy_source.register("lazy") { lazy_calls += 1; "lazy" }
lazy_target = Dry::Container.new
lazy_target.merge(lazy_source)
lazy_target.keys
lazy_target.each_key { |_key| }
check(lazy_calls == 0, "merge/keys/each_key do not invoke lazy factories")
check(lazy_target.resolve("lazy") == "lazy" && lazy_calls == 1, "lazy factory still resolves later")

# Explicit separator mapping.
mapped_source = container_with_separator(":")
mapped_source.namespace("alpha") { register("beta") { 1 } }
mapped_target = container_with_separator("/")
mapped_target.merge(mapped_source, separator_map: { ":" => "-" })
check(mapped_target.key?("alpha-beta") && mapped_target.resolve("alpha-beta") == 1,
      "separator_map re-projects hierarchical paths")

puts
if $failures.empty?
  puts "ALL MERGE SEPARATOR CHECKS PASSED"
  exit 0
else
  puts "#{$failures.size} CHECK(S) FAILED"
  $failures.each { |message| puts "  - #{message}" }
  exit 1
end
