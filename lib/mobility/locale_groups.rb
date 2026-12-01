# frozen_string_literal: true
require "mobility/util"

module Mobility
  # Whole-group language selection.
  #
  # This namespace provides a data-layer entry point that chooses a single
  # language version for a related group of fields, rather than letting each
  # field fall back independently. The first locale whose required fields are
  # all complete is adopted; optional fields follow their own declared policy.
  # Every decision is read from an immutable, version-pinned snapshot and is
  # returned with full provenance (adopted locale, data version, field sources,
  # and the step at which each incomplete candidate was skipped).
  module LocaleGroups
  end
end

require "mobility/locale_groups/field_contract"
require "mobility/locale_groups/group_contract"
require "mobility/locale_groups/snapshot"
require "mobility/locale_groups/versioned_store"
require "mobility/locale_groups/field_value"
require "mobility/locale_groups/group_selection"
require "mobility/locale_groups/selection_cache"
require "mobility/locale_groups/resolver"
require "mobility/locale_groups/views"
require "mobility/locale_groups/service"
require "mobility/locale_groups/mobility_source"
