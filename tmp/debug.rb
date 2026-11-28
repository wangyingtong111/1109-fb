# frozen_string_literal: true

$LOAD_PATH.unshift(File.expand_path('../lib', __dir__))
require 'liquid'

class StubFS
  def initialize(v) = @v = v
  def read_template_file(p) = @v.fetch(p)
end

partial = '{% for x in items limit:2 %}{% if x == "A" %}{% continue %}{% endif %}{{ x }}!' \
          '{% if x == "B" %}{% break %}{% endif %}{% endfor %}'
fs = StubFS.new('p' => partial)
env = Liquid::Environment.build(file_system: fs)
t = Liquid::Template.parse('{% render "p" with array as items %}', environment: env)
reg = Liquid::Registers.new(file_system: fs)
ctx = Liquid::Context.build(
  static_environments: { 'array' => %w[A B C D E] },
  registers: reg,
  environment: env,
  rethrow_errors: true,
)
puts t.render(ctx).inspect
