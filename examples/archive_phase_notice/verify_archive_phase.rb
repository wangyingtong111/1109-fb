# frozen_string_literal: true
# encoding: utf-8

# Offline archive verification for the structured same-name header update
# entry point (critical-mail-11 / X-Phase archive markers).
#
# This script performs no network or delivery work: it only builds local
# notifications, saves selection references and header copies, mutates the
# in-memory headers, and re-encodes/reopens messages to verify persistence.
#
# Run from the repository root:
#   ruby -Ilib examples/archive_phase_notice/verify_archive_phase.rb

$LOAD_PATH.unshift(File.expand_path('../../lib', __dir__))

require 'json'
require 'mail'

FAILURES = []
$check_count = 0

def check(name, actual, expected)
  $check_count += 1
  if actual == expected
    puts "[PASS] #{name}"
  else
    FAILURES << name
    puts "[FAIL] #{name}\n       actual=#{actual.inspect}\n       expected=#{expected.inspect}"
  end
end

def check_true(name, value)
  check(name, !!value, true)
end

def check_raises(name, error_class, message_pattern = nil)
  $check_count += 1
  begin
    yield
  rescue StandardError => error
    if error.is_a?(error_class) && (message_pattern.nil? || error.message.match?(message_pattern))
      puts "[PASS] #{name} (#{error.class}: #{error.message})"
    else
      FAILURES << name
      puts "[FAIL] #{name}: raised #{error.class}: #{error.message.inspect} " \
           "but expected #{error_class}#{message_pattern ? " #{message_pattern.inspect}" : ''}"
    end
  else
    FAILURES << name
    puts "[FAIL] #{name}: no exception raised, expected #{error_class}"
  end
end

def phase_values(message_or_header)
  header = message_or_header.respond_to?(:header) ? message_or_header.header : message_or_header
  header.fields.select { |field| field.name.downcase == 'x-phase' }.map(&:value)
end

def archived_notification
  Mail.read_from_string(
    "X-Phase: intake\r\n" \
    "X-Phase: review\r\n" \
    "X-Other: stable\r\n" \
    "\r\nhello"
  )
end

# --- Case 1: rewrite only the second X-Phase, order and neighbors survive ---
mail = archived_notification
reference = mail.header.references_for('X-Phase')[1]
receipt = reference.update('accepted')

check('main receipt is a position/value Hash receipt', receipt, position: 1, value: 'accepted')
check_true('main receipt reports applied', receipt.applied?)
check('main receipt records original zero-based position', receipt.position, 1)
check('main receipt records one-based occurrence', receipt.occurrence, 2)
check('main receipt records final value', receipt.final_value, 'accepted')

reopened = Mail.read_from_string(mail.encoded)
check('reopened phase values stay ordered', phase_values(reopened), %w[intake accepted])
check('other business header unchanged', reopened.header['X-Other'].value, 'stable')

encoded_phase_lines = mail.encoded.lines.grep(/^X-Phase:/).map(&:strip)
check('encoded phase lines in original order', encoded_phase_lines,
      ['X-Phase: intake', 'X-Phase: accepted'])
order_positions = [mail.encoded.index('X-Phase: intake'),
                   mail.encoded.index('X-Phase: accepted'),
                   mail.encoded.index('X-Other: stable')]
check_true('encoded ordering intake < accepted < X-Other',
           order_positions == order_positions.sort && order_positions.all?)

# --- Case 2: saved reference follows the field object across inserts --------
mail = archived_notification
saved_copy = mail.header.dup
reference = mail.header.references_for('X-Phase')[1]
token = reference.source_token

mail.header.fields.insert(1, Mail::Field.parse('X-Phase: inserted'))
receipt = reference.update('accepted')

check('insert-drift keeps original position', receipt.position, 1)
check('insert-drift reports current position', receipt.current_position, 2)
reopened = Mail.read_from_string(mail.encoded)
check('insert-drift reopened order', phase_values(reopened), %w[intake inserted accepted])

check('saved copy keeps original phase values', phase_values(saved_copy), %w[intake review])
saved_source = saved_copy.field_by_token(token)
check_true('saved copy still contains the selected source token', !saved_source.nil?)
check('saved source is the original second phase value', saved_source&.value, 'review')
check('saved source retains original position', saved_source&.position, 1)
check('receipt can locate the changed live source by token',
      receipt.source_in(mail.header)&.value, 'accepted')
check_true('receipt confirms against the live header', receipt.confirm_from(mail.header))
check_true('reference identity matches the saved copy field by token',
           reference.matches?(saved_source))

# --- Case 3: the selected record was replaced -> original candidate changed -
mail = archived_notification
reference = mail.header.references_for('X-Phase')[1]
mail.header.fields[1] = Mail::Field.parse('X-Phase: replaced')

receipt = reference.update('accepted')
check_true('replaced candidate receipt is stale', receipt.stale?)
check('stale receipt error text', receipt.error, 'original candidate changed')
check('stale receipt status', receipt.status, :original_candidate_changed)
check('stale receipt keeps original position', receipt.position, 1)
check('stale receipt keeps original candidate value', receipt.original_value, 'review')

check_raises('bang update raises OriginalCandidateChangedError',
             Mail::Header::OriginalCandidateChangedError, /original candidate changed/) do
  reference.update!('accepted')
end
check('header untouched after stale update', phase_values(mail), %w[intake replaced])
check_true('last header receipt is stale', mail.header.last_update_receipt.stale?)

# --- Case 4: alternate structured entry shapes -----------------------------
mail = archived_notification
field = mail.header['X-Phase'][1]
check('exact field object update returns receipt', field.update('accepted'),
      position: 1, value: 'accepted')
check('exact field object update persists', phase_values(mail), %w[intake accepted])

mail = archived_notification
check('absolute position update', mail.header.update_field(1, 'accepted'),
      position: 1, value: 'accepted')
check('absolute position update persists', phase_values(mail), %w[intake accepted])

mail = archived_notification
check('selector hash with zero-based occurrence',
      mail.header.update_field({ name: 'X-Phase', occurrence: 1 }, 'accepted'),
      position: 1, value: 'accepted')
check('selector hash update persists', phase_values(mail), %w[intake accepted])

mail = archived_notification
check('Message#update_field with occurrence keyword',
      mail.update_field('X-Phase', 'accepted', occurrence: 1),
      position: 1, value: 'accepted')
check('Message entry update persists', phase_values(mail), %w[intake accepted])

mail = archived_notification
field = mail['X-Phase'][1]
mail.headers(field => 'accepted')
check('Message#headers keyed by exact field', phase_values(mail), %w[intake accepted])
check('headers hash entry records receipt', mail.header.last_update_receipt,
      position: 1, value: 'accepted')

mail = archived_notification
mail.header.fields[1] = 'accepted'
check('FieldList string position assignment', phase_values(mail), %w[intake accepted])
check('string assignment round-trips', phase_values(Mail.read_from_string(mail.encoded)),
      %w[intake accepted])

mail = archived_notification
mail.header.fields[1].value = 'accepted'
check('direct Field#value= records receipt', mail.header.last_update_receipt,
      position: 1, value: 'accepted')

# --- Case 5: guards keep legacy semantics ----------------------------------
mail = archived_notification
check_raises('bare repeated name is ambiguous', Mail::Header::AmbiguousFieldError) do
  mail.header.update_field('X-Phase', 'accepted')
end
check('ambiguous call leaves values untouched', phase_values(mail), %w[intake review])

mail = archived_notification
check_raises('unknown absolute position raises', Mail::Header::UnknownPositionError) do
  mail.header.update_field_at(9, 'accepted')
end
check('unknown position leaves values untouched', phase_values(mail), %w[intake review])

header = Mail::Header.new("Subject: old\r\nX-Other: stable\r\n")
receipt = header.update_field('Subject', 'accepted')
check('singleton legacy-style structured update receipt', receipt,
      position: 0, value: 'accepted')
check('singleton round-trips new subject', Mail.read_from_string(header.encoded).subject,
      'accepted')
header['Subject'] = 'new'
check('legacy []= replacement still works', header['Subject'].value, 'new')
check('singleton stays a single field',
      header.fields.select { |field| field.name == 'Subject' }.size, 1)

# --- Case 6: other header parsing modes are unchanged -----------------------
mail = Mail.read_from_string(
  "To: Mikel <mikel@test.lindsaar.net>, Bob <bob@test.lindsaar.net>\r\n" \
  "X-Phase: intake\r\nX-Phase: review\r\nX-Other: stable\r\n\r\nhello"
)
mail.header.references_for('X-Phase')[1].update('accepted')
reopened = Mail.read_from_string(mail.encoded)
check('To addresses keep original address-list parsing', reopened.header['To'].addresses,
      %w[mikel@test.lindsaar.net bob@test.lindsaar.net])
check('address scenario phases', phase_values(reopened), %w[intake accepted])
check('address scenario neighbor', reopened.header['X-Other'].value, 'stable')

# A folded (re-folded after parsing) old duplicate field updates cleanly.
mail = Mail.read_from_string(
  "X-Phase: intake\r\n" \
  "X-Phase: review from\r\n local stage\r\n" \
  "X-Other: stable\r\n\r\nhello"
)
check('folded field unfolds to its full value',
      mail.header.references_for('X-Phase')[1].value, 'review from local stage')
mail.header.references_for('X-Phase')[1].update('accepted')
reopened = Mail.read_from_string(mail.encoded)
check('folded-field scenario phases', phase_values(reopened), %w[intake accepted])
check('folded-field scenario neighbor', reopened.header['X-Other'].value, 'stable')

# --- Summary / machine-readable receipt ------------------------------------
outcome = FAILURES.empty? ? 'pass' : 'fail'
result = {
  variant: 'local-archive',
  case_id: 'critical-mail-11',
  outcome: outcome,
  checks: $check_count,
  failures: FAILURES
}
puts 'GSB_MAIL_11_ARCHIVE=' + JSON.generate(result)

if FAILURES.empty?
  puts 'ALL_ARCHIVE_PHASE_CHECKS_PASSED'
  exit 0
else
  puts "ARCHIVE_PHASE_CHECKS_FAILED=#{FAILURES.size}"
  exit 1
end
