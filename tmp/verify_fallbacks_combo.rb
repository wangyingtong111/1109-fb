# frozen_string_literal: true

$LOAD_PATH.unshift File.expand_path('../lib', __dir__)
require 'date'
require 'i18n'

I18n.enforce_available_locales = false

class FallbackBackend < I18n::Backend::Simple
  include I18n::Backend::Fallbacks
end

def check(label, actual, expected)
  if actual == expected
    puts "PASS: #{label}"
  else
    puts "FAIL: #{label}\n  expected: #{expected.inspect}\n  actual:   #{actual.inspect}"
    @failed = true
  end
end

I18n.backend = FallbackBackend.new
I18n.fallbacks = I18n::Locale::Fallbacks.new(:'fr-CA' => :fr)

I18n.backend.store_translations(:'fr-CA',
  :date => { :day_names => %w(dimanche_ca l m m j v s),
             :month_names => [nil, 'janvier_ca', 'février_ca', nil, 'avril_ca'] })
I18n.backend.store_translations(:fr,
  :date => { :day_names => %w(dimanche_fr l m m j v s),
             :month_names => [nil, 'janvier_fr', 'février_fr', 'mars_fr', 'avril_fr'] })

date = Date.new(2008, 3, 2)

# Explicit name_fallback still controls name resolution and reports sources.
sources = {}
result = I18n.l(date, :locale => :'fr-CA', :format => '%A %B',
                :name_fallback => [:fr], :name_sources => sources)
check('explicit name fallback with Fallbacks module', result, 'dimanche_ca mars_fr')
check('sources with Fallbacks module', sources, { :A => :'fr-CA', :B => :fr })

# With name_fallback disabled, an existing-but-nil array position renders empty:
# the locale-level Fallbacks module only kicks in for entirely missing entries,
# which is the gap the per-position name fallback closes.
plain = I18n.l(date, :locale => :'fr-CA', :format => '%B')
check('nil array position renders empty when name fallback disabled', plain, '')

# Local present name still wins even though global fallbacks exist.
local = I18n.l(date, :locale => :'fr-CA', :format => '%A', :name_fallback => [:fr])
check('local name wins with both fallback mechanisms', local, 'dimanche_ca')

exit(@failed ? 1 : 0)
