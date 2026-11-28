$LOAD_PATH.unshift(File.join(Dir.pwd, 'lib'))
require 'liquid'

module Liquid
  class ForloopDrop
    alias_method :orig_init, :initialize
    def initialize(name, length, parentloop)
      warn "ForloopDrop new name=#{name} len=#{length} parent=#{parentloop&.index || 'NIL'}"
      orig_init(name, length, parentloop)
    end
  end
end

StubFS = Class.new do
  def initialize(h); @h = h; end
  def read_template_file(n); @h.fetch(n); end
end
partials = {
  'group' => '{% render "item" for group.items inherit_forloop %}',
  'item'  => 'P={{ forloop.parentloop.inspect }} idx={{ forloop.index }} pidx={{ forloop.parentloop.index }};',
}
fs = StubFS.new(partials)
env = Liquid::Environment.build(file_system: fs)
src = '{% for group in groups %}{% render "group" for group.items inherit_forloop %}{% endfor %}'
t = Liquid::Template.parse(src, environment: env)
puts "=> " + t.render!(Liquid::Context.build(static_environments: { 'groups' => [{ 'items' => [1] }] }, environment: env, registers: Liquid::Registers.new(file_system: fs)))
