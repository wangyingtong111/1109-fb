$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(name); @h.fetch(name); end
end

def run(source, partials, assigns = {})
  fs = StubFS.new(partials)
  env = Liquid::Environment.build(file_system: fs)
  t = Liquid::Template.parse(source, environment: env)
  t.render!(Liquid::Context.build(static_environments: assigns, environment: env, registers: Liquid::Registers.new(file_system: fs)))
end

# 1. inherit on a plain render (with) => no forloop at all
puts run('{% render "p" with x inherit_forloop %}', { 'p' => 'fl={{ forloop }};' }, { 'x' => 1 }).inspect

# 2. inherit for with no enclosing loop => parentloop nil, own loop works
puts run('{% render "p" for items inherit_forloop %}',
         { 'p' => '{{ forloop.index }}(parent={{ forloop.parentloop }}) ' },
         { 'items' => [1, 2] }).inspect

# 3. empty collection with inherit => no output
puts run('{% for g in groups %}{% render "p" for g.items inherit_forloop %}{% endfor %}',
         { 'p' => '{{ forloop.index }}' },
         { 'groups' => [{ 'items' => [] }] }).inspect

# 4. attribute form inherit_forloop: true and short alias, plus falsy
puts run('{% for g in groups %}{% render "p" for g.items inherit_forloop: true %}{% endfor %}',
         { 'p' => 'P{{ forloop.parentloop.index }}.{{ forloop.index }} ' },
         { 'groups' => [{ 'items' => [1, 2] }] }).inspect
puts run('{% for g in groups %}{% render "p" for g.items inherit %}{% endfor %}',
         { 'p' => 'A{{ forloop.parentloop.index }}.{{ forloop.index }} ' },
         { 'groups' => [{ 'items' => [1] }] }).inspect
puts run('{% for g in groups %}{% render "p" for g.items inherit_forloop: false %}{% endfor %}',
         { 'p' => 'F{{ forloop.parentloop.index }}.{{ forloop.index }} ' },
         { 'groups' => [{ 'items' => [1] }] }).inspect

# 5. dynamic flag expression
puts run('{% assign flag = true %}{% for g in groups %}{% render "p" for g.items inherit_forloop: flag %}{% endfor %}',
         { 'p' => 'D{{ forloop.parentloop.index }}.{{ forloop.index }} ' },
         { 'groups' => [{ 'items' => [1] }] }).inspect

# 6. same template used by enabled and adjacent disabled component
puts run('{% for g in groups %}[{% render "p" for g.items inherit_forloop %}|{% render "p" for g.items %}]{% endfor %}',
         { 'p' => '{{ forloop.index }}/{{ forloop.parentloop }} ' },
         { 'groups' => [{ 'items' => [1, 2] }] }).inspect
