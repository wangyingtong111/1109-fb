$LOAD_PATH.unshift("lib")
require "mail"
class OneShot
  def initialize(d); @d=d; @r=false; end
  def read; raise "c" if @r; @r=true; @d; end
end
one = OneShot.new("p")
m = Mail.new
m.attachments["a1.bin"] = { content: one }
m.attachments["a2.bin"] = { content: one }
m.encoded
p m.one_shot_body_registry.audit(one)
