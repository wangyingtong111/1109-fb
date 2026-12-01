$LOAD_PATH.unshift("lib")
require "mail"
require "stringio"

# End-to-end: batch reconciliation emails reusing one business description
description = { content: "old", mime_type: "text/plain" }

mail_a = Mail.new do
  from "system@example.com"
  to "alice@example.com"
  subject "Reconciliation A"
end
mail_a.attachments["note.txt"] = description

# caller mutates its own description between assemblies
description[:content] = "new"

mail_b = Mail.new do
  from "system@example.com"
  to "bob@example.com"
  subject "Reconciliation B"
end
mail_b.attachments["note.txt"] = description

# encode only after both are prepared
raw_a = mail_a.encoded
raw_b = mail_b.encoded

raise "A wrong" unless mail_a.attachments[0].decoded == "old"
raise "B wrong" unless mail_b.attachments[0].decoded == "new"
raise "desc content lost" unless description.key?(:content)
raise "desc mime lost" unless description.key?(:mime_type)
raise "A media lost" unless mail_a.attachments[0].mime_type == "text/plain"

# one-shot shared provider consumed by two attachments in one mail, prepared before encode
class SequentialSource
  def initialize(data); @data = data; @read = false; end
  def read
    raise "already drained" if @read
    @read = true; @data
  end
end
source = SequentialSource.new("receipt-bytes")
mail_c = Mail.new
mail_c.attachments["r1.dat"] = { content: source, mime_type: "application/octet-stream" }
mail_c.attachments["r2.dat"] = { content: source, mime_type: "application/octet-stream" }

audit_before = mail_c.one_shot_body_registry.audit(source)
raise "should be unread" unless audit_before[:read].empty? && audit_before[:unread].size == 2

raw_c = mail_c.encoded
raise "r1" unless mail_c.attachments[0].decoded == "receipt-bytes"
raise "r2" unless mail_c.attachments[1].decoded == "receipt-bytes"

audit_after = mail_c.one_shot_body_registry.audit(source)
raise "should all read" unless audit_after[:unread].empty? && audit_after[:read].size == 2

# real content type survives and a real transfer encoding is chosen
raise "cte missing" if mail_c.attachments[0].content_transfer_encoding.to_s.empty?
raise "mime" unless mail_c.attachments[0].mime_type == "application/octet-stream"

# non-ASCII bytes negotiate a binary-safe encoding while keeping the declared type
bin_source = SequentialSource.new("\xFF\x00\xFE".dup.force_encoding(Encoding::BINARY))
mail_d = Mail.new
mail_d.attachments["b.dat"] = { content: bin_source, mime_type: "application/octet-stream" }
mail_d.encoded
raise "binary cte" unless %w[base64 binary 8bit].include?(mail_d.attachments[0].content_transfer_encoding)
raise "binary mime" unless mail_d.attachments[0].mime_type == "application/octet-stream"

# round trip still parses
parsed = Mail.new(raw_c)
raise "round trip count" unless parsed.attachments.length == 2
raise "round trip content" unless parsed.attachments[0].decoded == "receipt-bytes"

puts "END-TO-END SCENARIO PASS"
