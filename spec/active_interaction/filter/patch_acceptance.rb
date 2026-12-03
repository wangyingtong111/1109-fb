# frozen_string_literal: true

# Standalone acceptance check for targeted sub-path patches.
#
# Run from the repository root with the task Ruby:
#   ruby -Ilib spec/active_interaction/filter/patch_acceptance.rb
#
# It only requires active_interaction (no RSpec/ActiveRecord) and exits
# non-zero when any requirement from the sub-path patching story fails.

require 'active_interaction'

$failures = []

def check(name, condition, detail = nil)
  if condition
    puts "PASS #{name}"
  else
    puts "FAIL #{name} #{detail.inspect}"
    $failures << name
  end
end

class IndustryAction < ActiveInteraction::Base
  hash :groups do
    integer :count, default: 0, desc: 'industry count'
    string :memo, desc: 'review memo'
  end

  array :items, index_errors: true, default: [] do
    hash do
      integer :count, default: 1
      string :label
    end
  end

  def execute
    { groups: groups, items: items }
  end
end

class TightByInheritance < IndustryAction
  patch_filter 'groups.count', required: true
end

main = TightByInheritance.run(groups: { memo: 'x' })
check('derived missing count reports groups.count alone',
      main.errors.attribute_names.map(&:to_s) == ['groups.count'],
      main.errors.attribute_names)
check('missing count has :missing type',
      main.errors.details[:'groups.count'] == [{ error: :missing }],
      main.errors.details)

valid = TightByInheritance.run!(groups: { memo: 'x', count: 2 })
check('legal count still processes sibling memo',
      valid[:groups][:count] == 2 && valid[:groups][:memo] == 'x',
      valid[:groups].to_h)

original = IndustryAction.run!(groups: { memo: 'x' })
check('original action keeps its old count default',
      original[:groups][:count] == 0 && original[:groups][:memo] == 'x',
      original[:groups].to_h)

class TightByImport < ActiveInteraction::Base
  import_filters IndustryAction, patches: { 'groups.count' => { required: true } }

  def execute
    groups
  end
end

imported = TightByImport.run(groups: { memo: 'y' })
check('import entry reports groups.count',
      imported.errors.attribute_names.map(&:to_s) == ['groups.count'],
      imported.errors.attribute_names)
imported_valid = TightByImport.run!(groups: { memo: 'y', count: 9 })
check('import entry keeps memo processing',
      imported_valid[:count] == 9 && imported_valid[:memo] == 'y',
      imported_valid.to_h)
check('import patch does not pollute source',
      IndustryAction.filters[:groups].filters[:count].options.key?(:default))
check('import patch uses an independent filter tree',
      TightByImport.filters[:groups].object_id != IndustryAction.filters[:groups].object_id)

begin
  Class.new(IndustryAction) do
    patch_filters('groups.nope' => { required: true }, 'ghost.path' => { required: true })
  end
  check('missing paths raise before instances', false)
rescue ActiveInteraction::FilterPatchError => error
  check('all missing paths are reported',
        error.missing_paths == ['groups.nope', 'ghost.path'], error.missing_paths)
  check('error message names the missing paths',
        error.message.include?('groups.nope') && error.message.include?('ghost.path'),
        error.message)
end

begin
  Class.new(IndustryAction) { patch_filter 'groups.count.too_deep', required: true }
  check('unresolvable deep path raises', false)
rescue ActiveInteraction::FilterPatchError => error
  check('diagnostics list available children',
        error.message.include?('available child filters'), error.message)
end

before_redeclare = IndustryAction.run!(groups: { memo: 'm' }, items: [{ label: 'a' }])
check('already constructed result keeps array default',
      before_redeclare[:items].first[:count] == 1, before_redeclare[:items])

%w[items.*.count items.0.count items[].count].each do |path|
  tight_array = Class.new(IndustryAction) { patch_filter path, required: true }
  invalid_array = tight_array.run(groups: { memo: 'm' }, items: [{ label: 'a' }])
  names = invalid_array.errors.attribute_names.map(&:to_s)
  check("#{path} reports nested array field", names.include?('items[0].count'), names)
  valid_array = tight_array.run!(groups: { memo: 'm' }, items: [{ count: 4, label: 'a' }])
  check("#{path} accepts replacement value", valid_array[:items].first[:count] == 4, valid_array[:items])
end

after_redeclare = IndustryAction.run!(groups: { memo: 'm' }, items: [{ label: 'a' }])
check('source nested-array same-name field unchanged',
      after_redeclare[:items].first[:count] == 1, after_redeclare[:items])
check('previously constructed object unchanged',
      before_redeclare[:items].first[:count] == 1)

dynamic_calls = 0
dynamic_default = lambda {
  dynamic_calls += 1
  'dynamic-memo'
}
DynamicBase = Class.new(ActiveInteraction::Base) do
  hash :groups, default: -> { {} } do
    integer :count, default: 0
    string :memo, default: dynamic_default
  end
end
check('dynamic default not run at base definition', dynamic_calls == 0, dynamic_calls)
Class.new(DynamicBase) { patch_filter 'groups.count', required: true }
check('dynamic default not run while copying/patching', dynamic_calls == 0, dynamic_calls)
dynamic_tight = Class.new(DynamicBase) do
  patch_filter 'groups.count', required: true

  def execute
    groups
  end
end
dynamic_outcome = dynamic_tight.run(groups: { count: 3 })
check('dynamic sub-rule still runs during execution',
      dynamic_outcome.valid? && dynamic_outcome.result[:memo] == 'dynamic-memo',
      dynamic_outcome.errors.full_messages)
check('dynamic value evaluated once per run', dynamic_calls == 1, dynamic_calls)

BlockTight = Class.new(IndustryAction) do
  patch_filter 'groups.count' do
    integer :count
  end
end
check('block replacement keeps sibling description',
      BlockTight.filters[:groups].filters[:memo].desc == 'review memo')
check('block replacement carries the field description',
      BlockTight.filters[:groups].filters[:count].desc == 'industry count')
check('block replacement makes count required',
      !BlockTight.filters[:groups].filters[:count].default?)
block_outcome = BlockTight.run(groups: { memo: 'z' })
check('block replacement reports groups.count',
      block_outcome.errors.attribute_names.map(&:to_s) == ['groups.count'],
      block_outcome.errors.attribute_names)

PlainImport = Class.new(ActiveInteraction::Base) do
  import_filters IndustryAction

  def execute
    groups
  end
end
plain = PlainImport.run!(groups: { memo: 'p' })
check('existing import entry still works', plain[:memo] == 'p' && plain[:count] == 0, plain.to_h)
check('existing import keeps shared filter objects',
      PlainImport.filters[:groups].equal?(IndustryAction.filters[:groups]))

PlainInherit = Class.new(IndustryAction)
check('plain inheritance still uses old default',
      PlainInherit.run!(groups: { memo: 'i' })[:groups][:count] == 0)

puts "GSB_PATCH_ACCEPTANCE failures=#{$failures.size}"
exit($failures.empty? ? 0 : 1)
