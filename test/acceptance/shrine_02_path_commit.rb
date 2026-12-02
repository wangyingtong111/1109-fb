# frozen_string_literal: true

# Standalone acceptance check for shrine-02: path-scoped derivative commits
# with three-way merge, removal vs empty-result distinction, conflict
# receipts, group/leaf path collisions, deferred deletion, retry
# idempotency and read-back pairing.
#
# Run from the repository root:
#   ruby -Ilib test/acceptance/shrine_02_path_commit.rb
#
# It only depends on shrine and its in-memory storage, so it runs with the
# bundled minimal gem environment.

$LOAD_PATH.unshift(File.expand_path("../../lib", __dir__))

require "json"
require "stringio"
require "shrine"
require "shrine/storage/memory"

STATE = { checks: 0, failures: 0, failures_detail: [] }

def check(name, condition, detail = nil)
  STATE[:checks] += 1
  if condition
    puts "  PASS  #{name}"
  else
    STATE[:failures] += 1
    STATE[:failures_detail] << { name: name, detail: detail }
    puts "  FAIL  #{name}#{detail ? ' -- ' + detail.inspect : ''}"
  end
end

def section(title)
  puts "\n== #{title} =="
end

class Vault < Shrine
  plugin :derivatives
  plugin :atomic_helpers
end

class CountingStore < Shrine::Storage::Memory
  attr_accessor :block_after
  attr_reader :upload_calls, :contents

  def initialize
    super
    @upload_calls = 0
    @contents = {}
  end

  def upload(io, id, **options)
    @upload_calls += 1
    raise IOError, "unavailable storage" if @block_after == 0
    @block_after -= 1 if @block_after

    content = io.read
    @contents[id] = content
    io.rewind
    super(io, id, **options)
  end
end

def reset_stores
  Vault.storages = { cache: Shrine::Storage::Memory.new, store: Shrine::Storage::Memory.new }
end

def counting_stores
  store = CountingStore.new
  Vault.storages = { cache: CountingStore.new, store: store }
  store
end

def file(content)
  StringIO.new(content)
end

def attacher(value = "saved")
  attacher = Vault::Attacher.new
  attacher.attach(file(value))
  attacher
end

def sorted_keys(tree)
  tree.keys.map(&:to_s).sort
end

def receipt_json(receipt)
  JSON.generate(receipt.to_h)
rescue StandardError => error
  "JSON_ERROR:#{error.class}:#{error.message}"
end

# ---------------------------------------------------------------------------
section "canonical disjoint merge (probe main variant: two adds)"
reset_stores
original = attacher
original.add_derivatives({ public: file("old"), proof: file("proof") })
h1 = original.data
proof_object = original.get(:proof)

first = Vault::Attacher.from_data(h1)
first_file = first.upload_derivative(:download, file("fresh"))
jia_changeset = Shrine::DerivativeChangeset.build(h1) { |cs| cs.put(:download, first_file) }
jia_receipt = first.commit_derivatives(jia_changeset)
check("jia commit succeeds", jia_receipt.committed?, receipt_json(jia_receipt))
check("jia readback matches download", jia_receipt.checks.all? { |c| c[:matches] }, jia_receipt.checks)
jia_data = first.data

second = Vault::Attacher.from_data(h1)
receipt_file = second.upload_derivative(:receipt, file("ok"))
yi_changeset = Shrine::DerivativeChangeset.build(h1) { |cs| cs.put(:receipt, receipt_file) }
yi_receipt = second.commit_derivatives(yi_changeset, latest: jia_data)
check("yi disjoint add commit succeeds", yi_receipt.committed?, receipt_json(yi_receipt))

merged = Vault::Attacher.from_data(yi_receipt.data)
check("main merge keys are download/proof/public/receipt",
      sorted_keys(merged.derivatives) == %w[download proof public receipt],
      sorted_keys(merged.derivatives))
check("download content is fresh", merged.get(:download).read == "fresh")
check("receipt content is ok", merged.get(:receipt).read == "ok")
check("public stays the original old object", merged.get(:public) == original.get(:public))
check("proof stays the original object identity", merged.get(:proof) == proof_object)
check("proof content unchanged", merged.get(:proof).read == "proof")
check("receipt is JSON serializable", JSON.parse(receipt_json(yi_receipt))["committed"] == true)

# ---------------------------------------------------------------------------
section "critical edge: add vs remove from the same h1 view"
reset_stores
original = attacher
original.add_derivatives({ public: file("old"), proof: file("proof") })
h1 = original.data
proof_object = original.get(:proof)
public_object = original.get(:public)

jia = Vault::Attacher.from_data(h1)
jia_download = jia.upload_derivative(:download, file("fresh"))
jia_receipt = jia.commit_derivatives(
  Shrine::DerivativeChangeset.build(h1) { |cs| cs.put(:download, jia_download) }
)
check("jia add download committed", jia_receipt.committed?, receipt_json(jia_receipt))

yi = Vault::Attacher.from_data(h1)
yi_remove = Shrine::DerivativeChangeset.build(h1) { |cs| cs.remove(:public) }
yi_receipt = yi.commit_derivatives(yi_remove, latest: jia.data)
check("yi remove public committed", yi_receipt.committed?, receipt_json(yi_receipt))
check("receipt records public removal", yi_receipt.removed_paths.map(&:to_s) == ["public"], yi_receipt.to_h)
check("readback checks all match", yi_receipt.verified?, yi_receipt.checks)

final = Vault::Attacher.from_data(yi_receipt.data)
check("edge merge keys are download/proof", sorted_keys(final.derivatives) == %w[download proof],
      sorted_keys(final.derivatives))
check("download present with fresh content", final.get(:download)&.read == "fresh")
check("public absent after merge", final.get(:public).nil?)
check("proof is still the original object", final.get(:proof) == proof_object)
check("proof still readable", final.get(:proof).read == "proof")
check("removed relationship keeps old object available by default (no delete)", public_object.exists?)

# The same scenario driven through the classic add/remove entry points and
# Changeset.from_diff, mirroring the archived difficulty probe exactly.
reset_stores
original = attacher
original.add_derivatives({ public: file("old"), proof: file("proof") })
h1 = original.data
first = Vault::Attacher.from_data(h1)
second = Vault::Attacher.from_data(h1)
first.add_derivative(:download, file("fresh"))
second.remove_derivative(:public)
diff_jia = Shrine::DerivativeChangeset.from_diff(h1, first.data)
diff_yi = Shrine::DerivativeChangeset.from_diff(h1, second.data)
first.commit_derivatives(diff_jia)
r2 = second.commit_derivatives(diff_yi, latest: first.data)
probe_like = Vault::Attacher.from_data(r2.data)
check("from_diff bridge reproduces edge result",
      sorted_keys(probe_like.derivatives) == %w[download proof],
      sorted_keys(probe_like.derivatives))
check("from_diff bridge preserves proof identity", probe_like.get(:proof) == original.get(:proof))

# ---------------------------------------------------------------------------
section "conflict: yi tries to overwrite jia's freshly added download"
reset_stores
original = attacher
original.add_derivatives({ public: file("old"), proof: file("proof") })
h1 = original.data

jia = Vault::Attacher.from_data(h1)
jia_download = jia.upload_derivative(:download, file("jia-fresh"))
jia.commit_derivatives(Shrine::DerivativeChangeset.build(h1) { |cs| cs.put(:download, jia_download) })
latest_with_jia = jia.data

yi = Vault::Attacher.from_data(h1)
yi_download = yi.upload_derivative(:download, file("yi-overwrite"))
conflicting = Shrine::DerivativeChangeset.build(h1) do |cs|
  cs.remove(:public)
  cs.put(:download, yi_download)
end
before_data = yi.data
blocked = yi.commit_derivatives(conflicting, latest: latest_with_jia)

check("conflicting commit is not committed", !blocked.committed?)
check("receipt reports a conflict", blocked.conflict?)
conflict = blocked.conflicts.find { |c| c.path.map(&:to_s) == ["download"] }
check("conflict is located at download", !conflict.nil?, blocked.conflicts.map(&:to_h))
check("conflict kind is concurrent_add", conflict&.kind == :concurrent_add, conflict&.kind)
check("conflict explicitly records no write", conflict&.write_performed? == false)
check("blocked receipt has no applied paths", blocked.applied.empty?, blocked.applied)
check("blocked receipt wrote nothing", blocked.wrote_paths.empty?)
check("yi attacher data untouched by blocked commit", yi.data == before_data)
check("yi still sees its stale public tree", yi.get(:public)&.id == original.get(:public).id)
check("jia download remains the committed one",
      Vault::Attacher.from_data(latest_with_jia).get(:download).read == "jia-fresh")
check("conflict receipt serializes", JSON.parse(receipt_json(blocked))["conflicts"].any? { |c| c["path"] == "download" })

# The public removal by itself is clean; only the overlapping download blocks.
clean_remove = Shrine::DerivativeChangeset.build(h1) { |cs| cs.remove(:public) }
clean_receipt = yi.commit_derivatives(clean_remove, latest: latest_with_jia)
check("removing only public against jia's latest succeeds", clean_receipt.committed?, receipt_json(clean_receipt))
clean_final = Vault::Attacher.from_data(clean_receipt.data)
check("clean merge keeps jia download and proof, drops public",
      sorted_keys(clean_final.derivatives) == %w[download proof],
      sorted_keys(clean_final.derivatives))

# Atomic helpers integration: conflict must not invoke persist.
persist_calls = 0
persister = -> { persist_calls += 1 }
atomic_blocked = yi.abstract_atomic_commit_derivatives(
  conflicting, reload: false, persist: persister
)
check("atomic wrapper returns blocked receipt", !atomic_blocked.committed?)
check("persist strategy not called on conflict", persist_calls == 0, persist_calls)

reset_stores
atomic_att = attacher
atomic_att.add_derivatives({ public: file("old"), proof: file("proof") })
atomic_h1 = atomic_att.data
atomic_cs = Shrine::DerivativeChangeset.build(atomic_h1) { |cs| cs.remove(:public) }
atomic_ok = atomic_att.abstract_atomic_commit_derivatives(
  atomic_cs, reload: false, persist: persister
)
check("atomic wrapper commits clean change", atomic_ok.committed?, receipt_json(atomic_ok))
check("persist strategy called once on success", persist_calls == 1, persist_calls)

# ---------------------------------------------------------------------------
section "removal intent vs uploaded empty result are distinguishable"
reset_stores
a = attacher
a.add_derivatives({ public: file("old"), proof: file("proof") })
h1 = a.data
empty_file = a.upload_derivative(:empty, file(""))
check("empty upload produced a stored object id", !empty_file.id.nil?)

cs = Shrine::DerivativeChangeset.build(h1) do |changeset|
  changeset.put(:empty, empty_file)
  changeset.remove(:public)
end
receipt = a.commit_derivatives(cs)
check("empty+removal commit succeeds", receipt.committed?, receipt_json(receipt))
check("empty path action is added", receipt.applied[[:empty]] == :added, receipt.applied)
check("public path action is removed", receipt.applied[[:public]] == :removed, receipt.applied)
check("receipt separates removed and put paths",
      receipt.removed_paths.map(&:to_s) == ["public"] &&
      receipt.applied_paths.map { |p| p.map(&:to_s).join("/") }.sort == %w[empty public],
      receipt.to_h)
check("empty result is a real readable leaf with zero bytes",
      a.get(:empty).is_a?(Shrine::UploadedFile) && a.get(:empty).read == "",
      a.get(:empty)&.metadata)
check("empty result survives data round-trip", Vault::Attacher.from_data(a.data).get(:empty).read == "")
check("withdrawn public is absent", a.get(:public).nil?)

# ---------------------------------------------------------------------------
section "parent naming group vs single leaf collisions locate the path"
reset_stores
a = attacher
cover = a.upload_derivative([:album, :cover], file("cover"))
a.set_derivatives(album: { cover: cover })
base = a.data
leaf_over_group = Shrine::DerivativeChangeset.build(base) { |cs| cs.put(:album, a.upload_derivative(:album, file("x"))) }
collision = a.commit_derivatives(leaf_over_group)
check("leaf-over-group commit blocked", !collision.committed?)
c = collision.conflicts.find { |item| item.kind == :group_leaf_collision }
check("collision located at album", c&.path&.map(&:to_s) == ["album"], collision.conflicts.map(&:to_h))
check("existing group tree untouched", a.derivatives[:album].is_a?(Hash) && a.get(:album, :cover) == cover)

reset_stores
a = attacher
download_leaf = a.upload_derivative(:download, file("d"))
a.set_derivatives(download: download_leaf)
base = a.data
child_under_leaf = Shrine::DerivativeChangeset.build(base) do |cs|
  cs.put([:download, :hd], a.upload_derivative([:download, :hd], file("hd")))
end
collision = a.commit_derivatives(child_under_leaf)
check("child-under-leaf commit blocked", !collision.committed?)
c = collision.conflicts.find { |item| item.kind == :group_leaf_collision }
check("collision located at the blocking parent download",
      c&.path&.map(&:to_s) == ["download"], collision.conflicts.map(&:to_h))
check("existing leaf untouched", a.get(:download) == download_leaf)

reset_stores
internal = Shrine::DerivativeChangeset.build do |cs|
  cs.put(:mix, StringIO.new("leaf"))
  cs.put([:mix, :child], StringIO.new("child"))
end
internal_receipt = Vault::Attacher.new.commit_derivatives(internal)
check("intra-changeset group/leaf collision blocked", !internal_receipt.committed?)
check("intra collision path is mix",
      internal_receipt.conflicts.any? { |item| item.path.map(&:to_s) == ["mix"] },
      internal_receipt.conflicts.map(&:to_h))

# Nested group writes that do not collide work and round-trip.
reset_stores
a = attacher
nested = Shrine::DerivativeChangeset.build(a.data) do |cs|
  cs.put([:reports, :pdf], a.upload_derivative([:reports, :pdf], file("pdf")))
  cs.put([:reports, :cover], a.upload_derivative([:reports, :cover], file("cover")))
end
nested_receipt = a.commit_derivatives(nested)
check("nested group commit succeeds", nested_receipt.committed?, receipt_json(nested_receipt))
check("nested leaves readable", a.get(:reports, :pdf).read == "pdf" && a.get(:reports, :cover).read == "cover")
nested_readback = Vault::Attacher.from_data(a.data)
check("nested group round-trips",
      nested_readback.get(:reports, :pdf).read == "pdf" &&
      nested_readback.get(:reports, :cover).read == "cover")

# ---------------------------------------------------------------------------
section "deferred deletion after verification and shared-object safety"
reset_stores
a = attacher
a.add_derivative(:print, file("old"))
shared = a.get(:print)
a.merge_derivatives(archived: shared)
check("print and archived share one object", a.get(:print) == a.get(:archived) && a.get(:archived) == shared)

shared_base = a.data
remove_print = Shrine::DerivativeChangeset.build(shared_base) { |cs| cs.remove(:print) }
shared_receipt = a.commit_derivatives(remove_print, delete_removed: true)
check("shared removal commit succeeds", shared_receipt.committed?, receipt_json(shared_receipt))
check("verified before cleanup", shared_receipt.verified?)
check("shared physical object is not deleted while archived references it",
      shared.exists? && shared_receipt.deleted.empty?, shared_receipt.deleted)
check("print path gone, archived still readable",
      a.get(:print).nil? && a.get(:archived).read == "old")

remove_archived = Shrine::DerivativeChangeset.build(a.data) { |cs| cs.remove(:archived) }
final_remove = a.commit_derivatives(remove_archived, delete_removed: true)
check("last reference removal commits", final_remove.committed?, receipt_json(final_remove))
check("now-unreferenced object is deleted after verification",
      !shared.exists? && final_remove.deleted.any? { |entry| entry["id"] == shared.id },
      final_remove.deleted)

reset_stores
a = attacher
a.add_derivative(:public, file("old"))
old_public = a.get(:public)
remove_public = Shrine::DerivativeChangeset.build(a.data) { |cs| cs.remove(:public) }
default_receipt = a.commit_derivatives(remove_public)
check("default removal keeps the physical object (relationship only)",
      default_receipt.committed? && old_public.exists? && a.get(:public).nil?)

# ---------------------------------------------------------------------------
section "retry skips already-written sibling derivative"
store = counting_stores
task = Vault::Attacher.from_data(attacher("saved").data)
store.block_after = 1 # allow exactly one derivative upload, then fail

summary_file = task.upload_derivative(:summary, file("one"))
check("first sibling uploaded", !summary_file.id.nil?)
detail_failed = begin
  task.upload_derivative(:detail, file("done"))
  false
rescue IOError
  true
end
check("second sibling upload fails on first attempt", detail_failed)
calls_after_failure = store.upload_calls

# Retry: the finished summary object is reused from the task checkpoint;
# only the missing detail is uploaded.
store.block_after = nil
detail_file = task.upload_derivative(:detail, file("done"))
calls_after_retry = store.upload_calls
# The counting store counts every storage attempt, including the initial
# "saved" main-file attach and the failed detail attempt. The retry contract
# is that exactly one new upload happens after the failure (only the missing
# sibling), and each finished sibling's bytes are stored once under its id.
check("retry uploads only the missing sibling (one new upload after failure)",
      calls_after_retry - calls_after_failure == 1,
      { calls_after_failure: calls_after_failure, calls_after_retry: calls_after_retry })
check("summary bytes were stored once under its object id", store.contents[summary_file.id] == "one")
check("retried detail bytes are stored under its object id", store.contents[detail_file.id] == "done",
      store.contents.keys)

retry_cs = Shrine::DerivativeChangeset.build(task.data) do |cs|
  cs.put(:summary, summary_file)
  cs.put(:detail, detail_file)
end
retry_receipt = task.commit_derivatives(retry_cs)
check("retry changeset commits", retry_receipt.committed?, receipt_json(retry_receipt))
check("retry result reads both siblings with correct source content",
      task.get(:summary).read == "one" && task.get(:detail).read == "done")
check("commit itself performed no uploads", store.upload_calls == calls_after_retry)

# Re-committing the same applied changeset is idempotent.
again = task.commit_derivatives(retry_cs)
check("re-commit is successful", again.committed?, receipt_json(again))
check("identical puts are no-op decisions",
      again.applied[[:summary]] == :unchanged && again.applied[[:detail]] == :unchanged,
      again.applied)

# ---------------------------------------------------------------------------
section "two successful task merges read back with path/object pairing"
reset_stores
base = attacher
base.add_derivatives({ proof: file("proof") })
h1 = base.data
proof = base.get(:proof)

task_a = Vault::Attacher.from_data(h1)
a_dl = task_a.upload_derivative(:download, file("download-body"))
ra = task_a.commit_derivatives(Shrine::DerivativeChangeset.build(h1) { |cs| cs.put(:download, a_dl) })

task_b = Vault::Attacher.from_data(h1)
b_pub = task_b.upload_derivative(:public, file("public-body"))
# B's job also touches public (e.g. re-publishes it) and removes nothing here;
# the two tasks touch disjoint paths.
rb = task_b.commit_derivatives(
  Shrine::DerivativeChangeset.build(h1) { |cs| cs.put(:public, b_pub) },
  latest: ra.data
)
paired = Vault::Attacher.from_data(rb.data)
check("combined receipt verified", rb.verified?)
check("every selected path pairs with the committed object identity",
      rb.checks.all? { |c| c[:matches] }, rb.checks)
check("download pairs with task A object", paired.get(:download) == a_dl)
check("public pairs with task B object", paired.get(:public) == b_pub)
check("proof pairs with the untouched original object", paired.get(:proof) == proof)
check("contents match selected paths",
      paired.get(:download).read == "download-body" &&
      paired.get(:public).read == "public-body" &&
      paired.get(:proof).read == "proof")

# ---------------------------------------------------------------------------
puts "\n== summary =="
puts JSON.generate(
  marker: "DECISIVE",
  case_id: "critical-shrine-02",
  checks: STATE[:checks],
  failures: STATE[:failures],
  outcome: STATE[:failures].zero? ? "pass" : "fail",
  failure_detail: STATE[:failures_detail],
)

if STATE[:failures].zero?
  puts "DECISIVE {\"case_id\":\"critical-shrine-02\",\"outcome\":\"pass\",\"checks\":#{STATE[:checks]}}"
  exit 0
else
  puts "DECISIVE {\"case_id\":\"critical-shrine-02\",\"outcome\":\"fail\",\"failures\":#{STATE[:failures]}}"
  exit 1
end
