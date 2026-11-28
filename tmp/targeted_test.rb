# frozen_string_literal: true

%w[
  test/integration/tags/for_tag_test.rb
  test/integration/tags/render_tag_test.rb
  test/integration/tags/include_tag_test.rb
  test/integration/tags/break_tag_test.rb
  test/integration/tags/continue_tag_test.rb
  test/integration/tags/table_row_test.rb
  test/unit/range_slice_unit_test.rb
  test/unit/tags/for_tag_unit_test.rb
].each { |file| require File.expand_path("../#{file}", __dir__) }
