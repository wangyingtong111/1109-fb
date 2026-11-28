$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

# strict2 must still reject an unknown bare keyword in the attribute area
begin
  Liquid::Environment.default.error_mode = :strict2
  Liquid::Template.parse('{% render "snippet" for items bogus_keyword %}')
  puts "NO ERROR (bad)"
rescue Liquid::SyntaxError => e
  puts "strict2 rejected unknown keyword: #{e.message}"
end

# break inside a render partial without a render-for but inside a real for: must not break the outer for
fs = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end.new('brk' => '{% break %}')
env = Liquid::Environment.build(file_system: fs)
out = Liquid::Template.parse('{% for i in (1..3) %}{{ i }}{% render "brk" %}{{ i }}{% endfor %}', environment: env)
  .render!(Liquid::Context.build(environment: env, registers: Liquid::Registers.new(file_system: fs)))
puts "break through isolated render (real for): #{out.inspect}"

# inherit flag placed before for? ensure it must be in attribute area; render 'p' inherit_forloop for x is odd
begin
  Liquid::Environment.default.error_mode = :lax
  t = Liquid::Template.parse('{% render "p" inherit_forloop for items %}')
  puts "lax accepted leading flag (lenient): #{t.root.nodelist.first.inspect[0,40]}"
rescue Liquid::SyntaxError => e
  puts "lax leading flag syntax error: #{e.message}"
end
