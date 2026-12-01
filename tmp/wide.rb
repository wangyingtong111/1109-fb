$LOAD_PATH.unshift("lib")
require "mail"

$fail = 0
def check(label, cond); puts "#{cond ? "PASS" : "FAIL"}: #{label}"; $fail += 1 unless cond; end

# Reading existing emails with attachments still works
%w[
  attachment_content_location.eml
  attachment_content_disposition.eml
  attachment_pdf.eml
  attachment_pdf_non_ascii.eml
  attachment_pdf_lf.eml
  attachment_with_encoded_name.eml
  attachment_with_base64_encoded_name.eml
  attachment_with_unquoted_name.eml
  attachment_nonascii_filename.eml
  attachment_message_rfc822.eml
  attachment_message_rfc822_inline_image.eml
].each do |f|
  mail = Mail.read(File.join("spec/fixtures/emails/attachment_emails", f))
  check("#{f} parses attachments", mail.attachments.length >= 1)
end

mail = Mail.read("spec/fixtures/emails/attachment_emails/attachment_content_disposition.eml")
check("content-disposition filename wins", mail.attachments[0].filename == "api.rb")

mail = Mail.read("spec/fixtures/emails/attachment_emails/attachment_pdf.eml")
check("pdf decoded length", mail.attachments[0].decoded.length == 1026)

mail = Mail.read("spec/fixtures/emails/attachment_emails/attachment_message_rfc822.eml")
check("rfc822 two attachments", mail.attachments.length == 2)
check("rfc822 nested length", mail.attachments[1].decoded.length == 1026)

# Plain (non-attachment) message bodies still work end to end
m = Mail.new do
  from "a@a.com"
  to "b@b.com"
  subject "hi"
  body "plain body text"
end
out = m.encoded
check("plain body encoded", out.include?("plain body text"))
m2 = Mail.new(out)
check("plain body round trip", m2.body.to_s.include?("plain body text"))

# multipart with text + attachment
m = Mail.new do
  from "a@a.com"
  to "b@b.com"
  subject "multi"
  body "hello body"
  add_file File.join("spec/fixtures/attachments/test.pdf")
end
out = m.encoded
m3 = Mail.new(out)
check("multipart attachment kept", m3.attachments.any? { |a| a.filename == "test.pdf" })
check("multipart text kept", m3.text_part && m3.text_part.decoded.include?("hello body"))

# YAML round trip of a message
require "yaml"; require "mail/yaml"
m = Mail.new { subject "y"; body "b" }
y = m.to_yaml
m4 = Mail::Message.from_yaml(y)
check("yaml subject", m4.subject == "y")

puts($fail.zero? ? "WIDE REGRESSION PASS" : "#{$fail} FAILURES")
exit($fail.zero? ? 0 : 1)


