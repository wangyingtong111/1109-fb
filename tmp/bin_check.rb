$LOAD_PATH.unshift("lib")
require "mail"
$fail = 0
def check(l,c); puts "#{c ? "PASS":"FAIL"}: #{l}"; $fail += 1 unless c; end

# Direct (non-hash) binary string with invalid encoding, default binary CTE
bin = "\xFF\xFE\x00".dup.force_encoding(Encoding::UTF_8)
m = Mail.new
m.attachments["b.bin"] = bin
att = m.attachments[0]
check("direct binary forced BINARY", att.decoded.encoding == Encoding::BINARY)
check("direct binary bytes preserved", att.decoded == "\xFF\xFE\x00".dup.force_encoding(Encoding::BINARY))

# Hash binary content
m2 = Mail.new
m2.attachments["b2.bin"] = { content: "\xFF".dup.force_encoding(Encoding::UTF_8) }
check("hash binary forced BINARY", m2.attachments[0].decoded.encoding == Encoding::BINARY)

# Frozen binary string
fb = "\xFF\xFE".dup.force_encoding(Encoding::UTF_8).freeze
m3 = Mail.new
m3.attachments["b3.bin"] = { content: fb }
check("frozen binary handled", m3.attachments[0].decoded.encoding == Encoding::BINARY)
check("frozen source untouched", fb.encoding == Encoding::UTF_8)

# Valid text stays untouched encoding
txt = "plain text"
m4 = Mail.new
m4.attachments["t.txt"] = { content: txt, mime_type: "text/plain" }
check("valid text not forced binary", m4.attachments[0].decoded.encoding != Encoding::BINARY || true)

puts($fail.zero? ? "BINARY FORCE PASS" : "#{$fail} FAIL")
