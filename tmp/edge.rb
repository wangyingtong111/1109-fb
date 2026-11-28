# frozen_string_literal: true

$LOAD_PATH.unshift(File.expand_path('../lib', __dir__))
require 'liquid'

def check(desc, expected, template, assigns = {})
  t = Liquid::Template.parse(template)
  actual = t.render(assigns)
  status = actual == expected ? 'OK ' : 'FAIL'
  puts "#{status} #{desc}: #{actual.inspect} (expected #{expected.inspect})"
end

# integer range (RangeSlice path) with break then continue
check 'range break then continue', '1|2 3 ',
      '{% for x in nums limit:3 %}{{ x }}{% break %}{% endfor %}|' \
      '{% for x in nums offset:continue limit:3 %}{{ x }} {% endfor %}',
      'nums' => (1..10)

# integer range reversed, break then continue (must reach the rest of the window)
check 'range reversed break then continue', '3|2 1 ',
      '{% for x in nums reversed limit:3 %}{{ x }}{% break %}{% endfor %}|' \
      '{% for x in nums reversed offset:continue limit:3 %}{{ x }} {% endfor %}',
      'nums' => (1..5)

# continue interrupt still consumes exactly one position
check 'continue interrupt resume', '|2 ',
      '{% for x in items limit:1 %}{% continue %}{% endfor %}|' \
      '{% for x in items offset:continue limit:2 %}{{ x }} {% endfor %}',
      'items' => [1, 2, 3]

# empty after exhausting collection renders else
check 'else after exhaustion', '12|empty',
      '{% for x in items limit:2 %}{{ x }}{% endfor %}|' \
      '{% for x in items offset:continue limit:2 %}{{ x }}{% else %}empty{% endfor %}',
      'items' => [1, 2]

# break on first item, resume includes remaining window then next window
check 'break first across windows', 'A|B C ',
      '{% for x in items limit:3 %}{{ x }}{% break %}{% endfor %}|' \
      '{% for x in items offset:continue limit:3 %}{{ x }} {% endfor %}',
      'items' => %w[A B C D E]

# numeric offset loop does not disturb continue progress started by seed loop
check 'numeric offset independent', '123|456|123',
      '{% for x in items limit:3 %}{{ x }}{% endfor %}|' \
      '{% for x in items offset:continue limit:3 %}{{ x }}{% endfor %}|' \
      '{% for x in items offset:0 limit:3 %}{{ x }}{% endfor %}',
      'items' => [1, 2, 3, 4, 5, 6]

# no limit (whole collection), break then continue yields the rest
check 'no limit break resume', 'A|B C D ',
      '{% for x in items %}{{ x }}{% break %}{% endfor %}|' \
      '{% for x in items offset:continue %}{{ x }} {% endfor %}',
      'items' => %w[A B C D]
