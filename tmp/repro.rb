# frozen_string_literal: true

$LOAD_PATH.unshift(File.expand_path('../lib', __dir__))
require 'liquid'

def render(template, assigns = {}, partials = nil)
  file_system = StubFS.new(partials || {})
  environment = Liquid::Environment.build(file_system: file_system)
  t = Liquid::Template.parse(template, environment: environment)
  registers = Liquid::Registers.new(file_system: file_system)
  context = Liquid::Context.build(static_environments: assigns, registers: registers, environment: environment, rethrow_errors: true)
  t.render(context)
end

class StubFS
  def initialize(values)
    @values = values
  end

  def read_template_file(path)
    @values.fetch(path)
  end
end

puts '== 1) forward, continue + break, then resume =='
# First window: take up to 3 from A. A continues, B outputs two lines then break.
array = %w[A B C D E]
t1 = '{% for x in array limit:3 %}' \
     '{% if x == "A" %}{% continue %}{% endif %}' \
     '{{ x }}-1 {{ x }}-2 ' \
     '{% if x == "B" %}{% break %}{% endif %}' \
     '{% endfor %}'
t2 = '{% for x in array offset:continue limit:3 %}{{ x }} {% endfor %}'
puts render(t1 + '|' + t2, 'array' => array).inspect
# expect: "B-1 B-2 |C D E "

puts
puts '== 2) partial (render) loops same-named collection, then outer resumes =='
partial = '{% for x in items limit:2 %}{% if x == "A" %}{% continue %}{% endif %}{{ x }}!' \
          '{% if x == "B" %}{% break %}{% endif %}{% endfor %}'
outer = '{% render "p" with array as items %}|' \
        '{% for x in array limit:3 %}{% if x == "A" %}{% continue %}{% endif %}' \
        '{% if x == "B" %}{% break %}{% endif %}{% endfor %}|' \
        '{% for x in array offset:continue limit:3 %}{{ x }} {% endfor %}|' \
        '{% render "p" with array as items %}'
puts render(outer, { 'array' => array }, 'p' => partial).inspect

puts
puts '== 3) reversed same window: C then B early stop, resume still has A =='
tr1 = '{% for x in array reversed limit:3 %}' \
      '{% if x == "A" %}{% break %}{% endif %}' \
      '{{ x }} ' \
      '{% if x == "B" %}{% break %}{% endif %}' \
      '{% endfor %}'
tr2 = '{% for x in array reversed offset:continue limit:3 %}{{ x }} {% endfor %}'
puts render(tr1 + '|' + tr2, 'array' => array).inspect
# first window reversed [C,B,A]; visit C (output), visit B (output, break)
# expect: "C B |A "

puts
puts '== 4) reversed full windows without early stop (sanity) =='
tf = '{% for x in array reversed limit:3 %}{{ x }} {% endfor %}|' \
     '{% for x in array reversed offset:continue limit:3 %}{{ x }} {% endfor %}'
puts render(tf, 'array' => %w[A B C D E]).inspect
# expect: "C B A |E D "
