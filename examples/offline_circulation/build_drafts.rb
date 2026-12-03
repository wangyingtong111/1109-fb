# encoding: utf-8
# frozen_string_literal: true

# Offline circulation service - local reply-draft verification.
#
# Reads only local example mail and envelope evidence, exercises
# Mail::Message#reply with the receiving_identity convention, and writes draft
# .eml files plus JSON sidecars and a verification report. It never calls
# Mail#deliver and never sends anything.
#
# Run from the repository root:
#   ruby examples/offline_circulation/build_drafts.rb

require 'json'
require 'fileutils'
require 'digest'

$LOAD_PATH.unshift(File.expand_path('../../lib', __dir__))
require 'mail'

EXAMPLE_DIR = __dir__
FIXTURE_DIR = File.join(EXAMPLE_DIR, 'fixtures')
DRAFT_ROOT = File.join(EXAMPLE_DIR, 'drafts')
READY_DIR = File.join(DRAFT_ROOT, 'ready')
REVIEW_DIR = File.join(DRAFT_ROOT, 'review')
REPORT_DIR = File.join(EXAMPLE_DIR, 'reports')
REPORT_PATH = File.join(REPORT_DIR, 'verification-report.json')

FileUtils.rm_rf(DRAFT_ROOT)
FileUtils.mkdir_p([READY_DIR, REVIEW_DIR, REPORT_DIR])

FAILURES = []
RESULTS = []

def check(label, actual, expected)
  matched = actual == expected
  puts format('  [%<status>s] %<label>s', status: matched ? 'PASS' : 'FAIL', label: label)
  unless matched
    puts "         actual=#{actual.inspect}"
    puts "         expect=#{expected.inspect}"
    FAILURES << label
  end
  matched
end

def fixture_digests
  Dir[File.join(FIXTURE_DIR, '*')].sort.each_with_object({}) do |path, hash|
    hash[File.basename(path)] = Digest::SHA256.file(path).hexdigest
  end
end

FIXTURE_HASHES_BEFORE = fixture_digests

def load_envelope(name)
  return nil unless name
  data = JSON.parse(File.read(File.join(FIXTURE_DIR, name)))
  data['envelope_to']
end

def write_draft(case_id, draft, meta_extra)
  resolution = draft.receiving_identity_resolution
  folder = draft.draft_sendable? ? 'ready' : 'review'
  subdir = File.join(DRAFT_ROOT, folder)
  FileUtils.mkdir_p(subdir)
  eml_relative = File.join('drafts', folder, "#{case_id}.eml")
  eml_path = File.join(EXAMPLE_DIR, eml_relative)
  # Mail#encoded already uses CRLF; write binary so Windows text mode does
  # not double the carriage returns and break header folding on reload.
  File.binwrite(eml_path, draft.encoded)

  meta = {
    id: case_id,
    draft_file: eml_relative,
    status: resolution.status.to_s,
    sendable: draft.draft_sendable?,
    explanation: resolution.explanation,
    resolution: resolution.to_h,
    thread: {
      to: draft.to,
      subject: draft.subject,
      in_reply_to: draft.in_reply_to,
      references: draft.references
    }
  }.merge(meta_extra)
  File.write(File.join(subdir, "#{case_id}.meta.json"), JSON.pretty_generate(meta))
  RESULTS << meta

  puts "  -> #{eml_relative} (#{resolution.status}, sendable=#{draft.draft_sendable?})"
  meta
end

def build_case(case_id, title, fixture_name, declared: nil, display_name: nil,
               envelope_file: nil, body: nil)
  puts "\n== #{case_id} #{title}"
  original = Mail.read(File.join(FIXTURE_DIR, fixture_name))
  envelope = load_envelope(envelope_file)
  original.smtp_envelope_to = envelope if envelope

  options = {}
  options[:receiving_identity] = declared if declared
  options[:receiving_display_name] = display_name if display_name
  draft = original.reply(**options)
  draft.body = body if body
  draft.charset = 'UTF-8'

  meta = write_draft(case_id, draft, {
    title: title,
    fixture: fixture_name,
    declared: declared,
    display_name: display_name,
    envelope_evidence: envelope
  })
  [original, draft, meta]
end

READY_BODY_ARCHIVE = <<~BODY
  您好：

  档案队列（archive@example.test）已受理本次离线传阅调阅请求。
  本回复以档案队列的接件身份发出，并沿原 Reply-To / Message-ID 线程链回执。

  档案队列 经办
BODY

REVIEW_BODY_PREFIX = "【待核对接件身份，本草稿不可发送】\n\n"

# Case 00: single To - the historical default path keeps working.
_, draft00, _meta00 = build_case(
  '00-single-to-default',
  'single To uses the default first/only address',
  'notification-single.eml',
  body: "Archive queue acknowledges the single-recipient notice.\n"
)
check('00 from archive', draft00.from, ['archive@example.test'])
check('00 to Reply-To handler', draft00.to, ['handler@example.test'])
check('00 in-reply-to', draft00.in_reply_to, 'single-parent@local.test')
check('00 status default', draft00.receiving_identity_status, :default)
check('00 sendable', draft00.draft_sendable?, true)

# Case 01: headline scenario - two To queues, app declares archive, envelope
# independently confirms archive.
_, draft01, meta01 = build_case(
  '01-archive-envelope-verified',
  'two To queues; app declares archive; envelope confirms archive',
  'notification-archive.eml',
  declared: 'archive@example.test',
  envelope_file: 'envelope-agree.json',
  body: READY_BODY_ARCHIVE
)
check('01 from archive', draft01.from, ['archive@example.test'])
check('01 not intake', draft01.from.include?('intake@example.test'), false)
check('01 to original Reply-To', draft01.to, ['handler@example.test'])
check('01 in-reply-to original Message-ID', draft01.in_reply_to, 'parent@local.test')
check('01 references chain', draft01.references, 'parent@local.test')
check('01 subject Re:', draft01.subject, 'Re: Offline circulation notice - archive retrieval')
check('01 status selected', draft01.receiving_identity_status, :selected)
check('01 reason envelope_verified',
      draft01.receiving_identity_resolution.reason_codes, ['envelope_verified'])
check('01 sendable', draft01.draft_sendable?, true)
check('01 status header', draft01['X-Receiving-Identity-Status'].to_s, 'selected')

# Case 02: no envelope evidence - use the application-declared candidate.
_, draft02, _meta02 = build_case(
  '02-archive-no-envelope',
  'no envelope evidence; trust the application-declared candidate',
  'notification-archive.eml',
  declared: 'archive@example.test',
  body: READY_BODY_ARCHIVE
)
check('02 envelope evidence empty', draft02.receiving_identity_resolution.envelope_addresses, [])
check('02 from archive', draft02.from, ['archive@example.test'])
check('02 status selected', draft02.receiving_identity_status, :selected)
check('02 reason application_declared',
      draft02.receiving_identity_resolution.reason_codes, ['application_declared'])
check('02 sendable', draft02.draft_sendable?, true)

# Case 03: same address with different display names - follow app instruction.
_, draft03, meta03 = build_case(
  '03-display-name-disambiguation',
  'duplicate address with two display names; app phrase selects 档案队列',
  'notification-display-name.eml',
  declared: '档案队列 <archive@example.test>',
  body: "档案队列（档案收件显示名）回复：已受理。\n"
)
check('03 address archive', draft03.from, ['archive@example.test'])
check('03 display name follows app instruction',
      draft03[:from].display_names, ['档案队列'])
check('03 status selected', draft03.receiving_identity_status, :selected)
saved03 = Mail.read(File.join(EXAMPLE_DIR, meta03[:draft_file]))
check('03 saved draft display name round-trip', saved03[:from].display_names, ['档案队列'])
check('03 saved draft from round-trip', saved03.from, ['archive@example.test'])

# Case 04: declared alias absent from candidates - wait for a human; never
# silently pick the first To (intake).
_, draft04, meta04 = build_case(
  '04-declared-alias-missing',
  'declared alias absent from To candidates -> needs review',
  'notification-archive.eml',
  declared: 'records@example.test',
  envelope_file: 'envelope-agree.json',
  body: "#{REVIEW_BODY_PREFIX}应用声明的接件别名 records@example.test 不在实际 To 候选中，\n" \
        "已保留候选列表并转经办核对；未从 intake@example.test 或 archive@example.test 静默代选。\n"
)
res04 = draft04.receiving_identity_resolution
check('04 status needs_review', draft04.receiving_identity_status, :needs_review)
check('04 not sendable', draft04.draft_sendable?, false)
check('04 keeps declared identity', draft04.from, ['records@example.test'])
check('04 does not fall back to intake', draft04.from != ['intake@example.test'], true)
check('04 reason not-in-candidates', res04.reason_codes, ['declared_identity_not_in_recipients'])
check('04 candidates in To order', res04.candidate_addresses,
      %w[intake@example.test archive@example.test])
check('04 review header', draft04['X-Receiving-Identity-Status'].to_s, 'needs_review')
check('04 routed to review folder', meta04[:draft_file].start_with?('drafts/review/'), true)
check('04 thread still built', draft04.in_reply_to, 'parent@local.test')

# Case 05: app identity (archive) vs readable envelope (intake) conflict.
_, draft05, meta05 = build_case(
  '05-envelope-conflict',
  'app declares archive but envelope recipients say intake -> conflict',
  'notification-archive.eml',
  declared: 'archive@example.test',
  envelope_file: 'envelope-conflict.json',
  body: "#{REVIEW_BODY_PREFIX}应用声明接件身份为 archive@example.test，" \
        "但本轮可读信封的实际收件人为 intake@example.test，两项明确证据矛盾。\n" \
        "候选（按 To 顺序）：intake@example.test, archive@example.test。请经办核对后再生成可发送草稿。\n"
)
res05 = draft05.receiving_identity_resolution
probe_edge = [res05.status.to_s, res05.candidate_addresses]
check('05 probe target shape', probe_edge,
      ['needs_review', %w[intake@example.test archive@example.test]])
check('05 status needs_review', draft05.receiving_identity_status, :needs_review)
check('05 not sendable', draft05.draft_sendable?, false)
check('05 reason envelope conflict', res05.reason_codes, ['envelope_identity_conflict'])
check('05 envelope evidence', res05.envelope_addresses, ['intake@example.test'])
check('05 routed to review folder', meta05[:draft_file].start_with?('drafts/review/'), true)
check('05 explanation mentions verification', res05.explanation.include?('待核对'), true)
check('05 thread built along reply headers',
      [draft05.to, draft05.in_reply_to, draft05.references],
      [['handler@example.test'], 'parent@local.test', 'parent@local.test'])

# Case 06: later local subject edit on the saved ready draft must not reset
# the saved receiving identity to the first To list item.
puts "\n== 06 subject-edit persistence on saved draft"
draft01_path = File.join(EXAMPLE_DIR, meta01[:draft_file])
edited = Mail.read(draft01_path)
edited.subject = 'Re: Offline circulation notice - archive retrieval (local subject edit)'
edited.charset = 'UTF-8'
edited_path = File.join(READY_DIR, '06-subject-edit-persisted.eml')
File.binwrite(edited_path, edited.encoded)
reopened = Mail.read(edited_path)
check('06 identity stays archive after subject edit', reopened.from, ['archive@example.test'])
check('06 subject edit persisted', reopened.subject.gsub(/\s+/, ' ').include?('local subject edit'), true)
check('06 thread survives edit', reopened.in_reply_to, 'parent@local.test')
RESULTS << {
  id: '06-subject-edit-persisted',
  draft_file: 'drafts/ready/06-subject-edit-persisted.eml',
  status: 'selected',
  sendable: true,
  thread: { to: reopened.to, subject: reopened.subject, in_reply_to: reopened.in_reply_to }
}

fixture_hashes_after = fixture_digests
check('fixture files were not modified', fixture_hashes_after, FIXTURE_HASHES_BEFORE)

report = {
  generated_at: Time.now.iso8601,
  ruby: RUBY_VERSION,
  mail_version: Mail::VERSION::STRING,
  convention: 'Mail::Message#reply(receiving_identity: ..., receiving_display_name: ..., envelope_to: ...)',
  delivery: 'drafts only; no Mail#deliver call was made',
  all_passed: FAILURES.empty?,
  failures: FAILURES,
  probe_critical_mail_09: {
    main: { actual: [draft01.from, draft01.to, draft01.in_reply_to],
            expected: [['archive@example.test'], ['handler@example.test'], 'parent@local.test'] },
    edge_round3: { actual: probe_edge,
                   expected: ['needs_review', %w[intake@example.test archive@example.test]] }
  },
  cases: RESULTS
}
File.write(REPORT_PATH, JSON.pretty_generate(report))

puts "\nGSB_MAIL_09_CASE=#{JSON.generate(variant: 'local-example', case_id: 'critical-mail-09', outcome: FAILURES.empty? ? 'pass' : 'fail', observed: JSON.generate(main: report[:probe_critical_mail_09][:main], edge: report[:probe_critical_mail_09][:edge_round3]))}"
puts "Report: examples/offline_circulation/reports/verification-report.json"

if FAILURES.empty?
  puts 'ALL_OFFLINE_DRAFT_CHECKS_PASSED'
  exit 0
else
  puts "FAILURES: #{FAILURES.join('; ')}"
  exit 1
end
