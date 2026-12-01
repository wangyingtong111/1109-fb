$LOAD_PATH.unshift("lib")
require "mail"
require "stringio"

def check(label, cond)
  puts "#{cond ? "PASS" : "FAIL"}: #{label}"
  raise "FAILED: #{label}" unless cond
end

def wrapper(attachment)
  raw = attachment.instance_variable_get(:@body_raw)
  raw = attachment.body.raw_source if raw.nil?
  raw
end

# 1. Reusable template
template = { content: "old", mime_type: "text/plain" }
mail_a = Mail.new
mail_a.attachments["doc.txt"] = template
template[:content] = "new"
mail_b = Mail.new
mail_b.attachments["doc.txt"] = template
# string content is snapshotted at assignment (no stream to defer)
encoded_a = mail_a.encoded
encoded_b = mail_b.encoded
check("A keeps old", mail_a.attachments[0].decoded == "old")
check("B gets new", mail_b.attachments[0].decoded == "new")
check("template still has content key", template.key?(:content))
check("template still has mime key", template.key?(:mime_type))
check("A media declaration present", mail_a.attachments[0].mime_type == "text/plain")
check("template content untouched value", template[:content] == "new")
check("A encoded actually carries old", encoded_a.include?("old"))
check("B encoded actually carries new", encoded_b.include?("new"))

# 2. Frozen object accepted
frozen = { content: "x", mime_type: "text/plain" }.freeze
m = Mail.new
m.attachments["f.txt"] = frozen
check("frozen source accepted", m.attachments[0].decoded == "x")

# 3. precedence
m3 = Mail.new; m3.attachments["x"] = { content: "C", data: "D" }
check("data precedence retained", m3.attachments[0].decoded == "D")
m3b = Mail.new; m3b.attachments["x"] = { data: "D" }
check("data only", m3b.attachments[0].decoded == "D")
m3c = Mail.new; m3c.attachments["x"] = { content: "C" }
check("content only", m3c.attachments[0].decoded == "C")

# 4. explicit encoding + real content type
m4 = Mail.new
m4.attachments["x.png"] = { content: "hello", encoding: "base64", mime_type: "image/png" }
m4.encoded
check("explicit CTE base64", m4.attachments[0].content_transfer_encoding == "base64")
check("real content type preserved", m4.attachments[0].mime_type == "image/png")

# 5. reopenable stream read lazily
sio = StringIO.new("reopen-bytes")
m5 = Mail.new
m5.attachments["r.bin"] = { content: sio }
check("stream not read before encode", sio.pos == 0 && !wrapper(m5.attachments[0]).materialized?)
m5.encoded
check("stream read at encode", sio.eof? && !wrapper(m5.attachments[0]).is_a?(Mail::AttachmentBody))
check("reopen stream decoded", m5.attachments[0].decoded == "reopen-bytes")
pos_after_first = sio.pos
m5.encoded
check("re-encode does not touch stream again", sio.pos == pos_after_first)
check("re-encode still correct", m5.attachments[0].decoded == "reopen-bytes")

# 6. one-shot shared stream read once
class OneShot
  def initialize(data); @data = data; @read = false; end
  attr_reader :read_count
  def read
    raise "one-shot stream already consumed" if @read
    @read = true
    @read_count = 1
    @data
  end
end
one = OneShot.new("shared-payload")
m6 = Mail.new
m6.attachments["a1.bin"] = { content: one }
m6.attachments["a2.bin"] = { content: one }
check("one-shot not read while preparing", one.read_count.nil?)
m6.encoded
check("one-shot read exactly once", one.read_count == 1)
check("both attachments got payload", m6.attachments[0].decoded == "shared-payload" && m6.attachments[1].decoded == "shared-payload")

# 7. audit ranges (after encode, ask the message-level registry by source)
audit = m6.one_shot_body_registry.audit(one)
check("audit read has both tokens", audit[:read].sort == ["a1.bin#1", "a2.bin#2"])
check("audit unread empty", audit[:unread].empty?)
check("audit snapshot fixed", audit[:snapshot] == "shared-payload")

# 7b. audit before encoding shows unread
one2 = OneShot.new("p2")
m7 = Mail.new
m7.attachments["u1.bin"] = { content: one2 }
m7.attachments["u2.bin"] = { content: one2 }
pre = wrapper(m7.attachments[0]).audit
check("pre-encode audit unread has both", pre[:unread].size == 2 && pre[:unread].all? { |t| t.start_with?("u") } && pre[:read].empty?)

# 8. failure isolation
class BoomStream
  def initialize; @calls = 0; end
  attr_reader :calls
  def read; @calls += 1; raise "boom"; end
end
boom = BoomStream.new
desc = { content: boom, mime_type: "application/octet-stream" }
m8 = Mail.new
m8.attachments["good.bin"] = { content: "good-bytes" }
m8.attachments["bad.bin"] = desc
raised = false
begin
  m8.encoded
rescue RuntimeError => e
  raised = (e.message == "boom")
end
check("boom propagated", raised)
check("description not mutated", desc == { content: boom, mime_type: "application/octet-stream" })
check("good attachment still intact", m8.attachments["good.bin"].decoded == "good-bytes")
begin
  m8.encoded
rescue RuntimeError
end
check("boom retriable (source still readable-attempted)", boom.calls == 2)

# 9. callable provider lazily per use
calls = 0
provider = proc { calls += 1; "fresh-#{calls}" }
tpl = { content: provider }
n1 = Mail.new; n1.attachments["p.txt"] = tpl
n2 = Mail.new; n2.attachments["p.txt"] = tpl
check("provider not called while preparing", calls == 0)
n1.encoded
n2.encoded
check("callable called per use", calls == 2)
check("each use gets own reading", n1.attachments[0].decoded == "fresh-1" && n2.attachments[0].decoded == "fresh-2")
check("template keeps callable field", tpl[:content].equal?(provider))

# 10. filename path fills content without mutating hash, and content wins
path = File.expand_path("spec/fixtures/attachments/test.txt") rescue nil
unless path && File.exist?(path)
  Dir.mkdir("tmp/fix") unless Dir.exist?("tmp/fix")
  path = File.expand_path("tmp/fix/sample.txt")
  File.binwrite(path, "file-bytes")
end
fh = { filename: path }
m10 = Mail.new
m10.attachments[File.basename(path)] = fh
check("file content loaded", m10.attachments[0].decoded == "file-bytes")
check("filename hash not mutated", fh == { filename: path })

puts "ALL CHECKS PASSED"








