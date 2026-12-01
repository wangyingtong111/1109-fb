$LOAD_PATH.unshift("lib")
require "mail"
require "stringio"

def fixture_path(*p); File.join("spec/fixtures", *p); end
def read_raw_fixture(*p); File.open(fixture_path(*p), "rb", &:read); end
def check_decoded(actual, expected)
  raise "binary mismatch" unless actual.encoding == Encoding::BINARY && actual == expected.dup.force_encoding(Encoding::BINARY)
end

module Kernel
  def expect(actual); Expectation.new(actual); end
end
class Expectation
  def initialize(actual); @actual = actual; end
  def to(matcher); matcher.check(@actual); self; end
  def not_to(matcher); matcher.check_not(@actual); self; end
end
def eq(v); EqMatcher.new(v); end
def have_key(k); KeyMatcher.new(k); end
class EqMatcher
  def initialize(v); @v = v; end
  def check(a); raise "expected #{@v.inspect}, got #{a.inspect}" unless a == @v; end
  def check_not(a); raise "expected #{a.inspect} != #{@v.inspect}" if a == @v; end
end
class KeyMatcher
  def initialize(k); @k = k; end
  def check(a); raise "missing key #{@k}" unless a.key?(@k); end
end
class Object
  def be_truthy; TruthyMatcher.new; end
  def be_empty; EmptyMatcher.new; end
end
class TruthyMatcher
  def check(a); raise "expected truthy" unless a; end
end
class EmptyMatcher
  def check(a); raise "expected empty" unless a.empty?; end
end
class Numeric
  def eq(v); EqMatcher.new(v); end
end
class Symbol
  def eq(v); EqMatcher.new(v); end
end
def raise_error(msg = nil)
  RaiseMatcher.new(msg)
end
class RaiseMatcher
  def initialize(msg); @msg = msg; end
  def check(_a); raise "expected block"; end
  def check_not(_a); end
end
class Proc
  def to(matcher)
    if matcher.is_a?(RaiseMatcher)
      begin
        call
      rescue => e
        raise "wrong error #{e.message}" if matcher.instance_variable_get(:@msg) && e.message != matcher.instance_variable_get(:@msg)
        return
      end
      raise "expected raise"
    else
      result = call
      matcher.check(result)
    end
  end
end

$count = 0
def it(name); $count += 1; yield; puts "PASS: #{name}"; rescue => e; puts "FAIL: #{name}: #{e.message}"; exit 1; end
def describe(_name); yield; end

@test_png = read_raw_fixture("attachments", "test.png")
@mail = Mail.new

# === reusable descriptions ===
description = { :content => @test_png, :mime_type => "image/png" }
@mail.attachments["test.png"] = description
raise unless description == { :content => @test_png, :mime_type => "image/png" }
raise unless description.key?(:content) && description.key?(:mime_type)
it "does not mutate supplied Hash" do end

frozen = { :content => @test_png, :mime_type => "image/png" }.freeze
m = Mail.new; m.attachments["test.png"] = frozen
check_decoded(m.attachments[0].decoded, @test_png)
it "accepts frozen Hash" do end

description = { :content => "old", :mime_type => "text/plain" }
mail_a = Mail.new; mail_a.attachments["doc.txt"] = description
description[:content] = "new"
mail_b = Mail.new; mail_b.attachments["doc.txt"] = description
raise unless mail_a.attachments[0].decoded == "old"
raise unless mail_b.attachments[0].decoded == "new"
raise unless mail_a.attachments[0].mime_type == "text/plain"
raise unless description[:content] == "new"
it "reused description independent" do end

mail = Mail.new; mail.attachments["x"] = { :content => "C", :data => "D" }
raise unless mail.attachments[0].decoded == "D"
mail = Mail.new
mail.attachments["x.png"] = { :content => "hello", :mime_type => "image/png", :encoding => "base64" }
mail.encoded
raise unless mail.attachments[0].mime_type == "image/png"
raise unless mail.attachments[0].content_transfer_encoding == "base64"
it "precedence and media" do end

path = fixture_path("attachments", "test.pdf")
description = { :filename => path }
mail = Mail.new; mail.attachments["test.pdf"] = description
raise unless mail.attachments[0].decoded == read_raw_fixture("attachments", "test.pdf")
raise unless description == { :filename => path }
it "filename path not written back" do end

# === streams ===
stream = StringIO.new("stream-bytes")
mail = Mail.new; mail.attachments["r.bin"] = { :content => stream }
raise unless stream.pos == 0
mail.encoded
raise unless stream.eof?
raise unless mail.attachments[0].decoded == "stream-bytes"
pos = stream.pos
mail.encoded
raise unless stream.pos == pos
it "reopenable stream lazy + cached" do end

source = Object.new
def source.read
  raise "consumed" if @consumed
  @consumed = true; "shared-payload"
end
mail = Mail.new
mail.attachments["a1.bin"] = { :content => source }
mail.attachments["a2.bin"] = { :content => source }
mail.encoded
raise unless mail.attachments[0].decoded == "shared-payload"
raise unless mail.attachments[1].decoded == "shared-payload"
it "one-shot read once" do end

source2 = Object.new
def source2.read
  raise "consumed" if @c
  @c = true; "payload"
end
mail = Mail.new
mail.attachments["u1.bin"] = { :content => source2 }
mail.attachments["u2.bin"] = { :content => source2 }
audit = mail.one_shot_body_registry.audit(source2)
raise unless audit[:read].empty? && audit[:unread].size == 2
mail.encoded
audit = mail.one_shot_body_registry.audit(source2)
raise unless audit[:unread].empty? && audit[:read].size == 2 && audit[:snapshot] == "payload"
it "audit ranges" do end

failing = Object.new
def failing.read; @calls = (@calls || 0) + 1; raise "boom"; end
def failing.calls; @calls || 0; end
description = { :content => failing, :mime_type => "application/octet-stream" }
mail = Mail.new
mail.attachments["good.bin"] = { :content => "good-bytes" }
mail.attachments["bad.bin"] = description
begin; mail.encoded; raise "no boom"; rescue RuntimeError => e; raise unless e.message == "boom"; end
raise unless description == { :content => failing, :mime_type => "application/octet-stream" }
raise unless mail.attachments["good.bin"].decoded == "good-bytes"
begin; mail.encoded; rescue RuntimeError; end
raise unless failing.calls == 2
it "failure isolation and retry" do end

calls = 0
provider = proc { calls += 1; "fresh-#{calls}" }
template = { :content => provider }
first = Mail.new; first.attachments["p.txt"] = template
second = Mail.new; second.attachments["p.txt"] = template
raise unless calls == 0
first.encoded; second.encoded
raise unless calls == 2
raise unless first.attachments[0].decoded == "fresh-1"
raise unless second.attachments[0].decoded == "fresh-2"
raise unless template[:content].equal?(provider)
it "callable per use" do end

puts "ALL SPEC-SHIM CHECKS PASS (#{$count} it blocks declared)"
