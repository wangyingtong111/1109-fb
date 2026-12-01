$LOAD_PATH.unshift("lib")
require "mail"

class OneShot
  def initialize(data); @data = data; @read = false; end
  attr_reader :read_count
  def read
    raise "consumed" if @read
    @read = true; @read_count = 1; @data
  end
end

one = OneShot.new("shared-payload")
m6 = Mail.new
m6.attachments["a1.bin"] = { content: one }
m6.attachments["a2.bin"] = { content: one }
w1 = m6.attachments[0].body.raw_source
w2 = m6.attachments[1].body.raw_source
puts "w1 class=#{w1.class} w2 class=#{w2.class}"
r1 = w1.instance_variable_get(:@registry)
r2 = w2.instance_variable_get(:@registry)
puts "same registry=#{r1.equal?(r2)}"
puts "r1=#{r1.class} r2=#{r2.class}"
puts "parts list id=#{m6.body.parts.object_id}"
puts "registry via parts=#{m6.body.parts.one_shot_body_registry.object_id rescue "n/a"}"
