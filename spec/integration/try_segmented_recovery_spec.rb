# frozen_string_literal: true

class TrySegmentedArchiveFixture
  attr_reader :formal_ids,
              :registrations,
              :checks,
              :remedies,
              :interim_credentials,
              :branch_credential,
              :next_number,
              :independent_checks

  def initialize
    @formal_ids = []
    @registrations = 0
    @checks = 0
    @remedies = 0
    @interim_credentials = {}
    @branch_credential = nil
    @next_number = nil
    @independent_checks = 0

    register_work_number!("T7")
    store_independent_route!
  end

  def register_work_number!(number)
    @registrations += 1
    @formal_ids << number unless @formal_ids.include?(number)
    number
  end

  def check_archive!
    @checks += 1
    raise IOError, "temporary local material wait" if @checks == 1

    "T7-archive-ready"
  end

  def repair!(error, stage)
    @remedies += 1
    credential = "INTERIM-#{@remedies}"
    @interim_credentials[:remedy] = credential
    stage.credential = credential

    raise ArgumentError, "remedy rule rejected #{error.class}" if @remedies == 1

    "T7-repaired-#{credential}"
  end

  def store_independent_route!
    @independent_checks += 1
    @branch_credential = "BRANCH-CRED-OK"
    @next_number = "NEXT-9"
  end

  def discard_temporary_steps!
    @interim_credentials.clear
  end
end

RSpec.describe "Dry::Monads::Try segmented recovery workflow" do
  it "keeps the registered work number, separates stage causes, and resumes only the remedy" do
    record = TrySegmentedArchiveFixture.new

    first_check = Dry::Monads::Try[IOError, ArgumentError] do
      record.check_archive!
    end
    receipt = first_check.recover_segmented(
      IOError,
      ArgumentError,
      record_id: "T7"
    ) do |error, stage|
      record.repair!(error, stage)
    end

    expect(record.registrations).to eq(1)
    expect(record.formal_ids).to eq(["T7"])
    expect(record.checks).to eq(1)
    expect(record.remedies).to eq(1)
    expect(record.independent_checks).to eq(1)
    expect(record.next_number).to eq("NEXT-9")
    expect(record.branch_credential).to eq("BRANCH-CRED-OK")

    expect(receipt.status).to eq(:recovery_failed)
    expect(receipt.primary_exception).to be_a(IOError)
    expect(receipt.recovery_exception).to be_a(ArgumentError)
    expect(receipt.failure_sources.map(&:stage)).to eq([:check, :remedy])
    expect(receipt.next_stage).to eq(:remedy)
    expect(receipt.recovery_stage.credential).to eq("INTERIM-1")

    failed_result = receipt.to_result
    expect(failed_result).to be_a(Dry::Monads::Result::Failure)
    expect(failed_result.failure).to be(receipt)
    expect(failed_result.failure.primary_exception).to be_a(IOError)
    expect(failed_result.failure.recovery_exception).to be_a(ArgumentError)

    resume_stage = record.interim_credentials.any? ? :remedy : receipt.next_stage
    expect(resume_stage).to eq(:remedy)

    receipt.retry_recovery!

    expect(record.checks).to eq(1)
    expect(record.registrations).to eq(1)
    expect(record.independent_checks).to eq(1)
    expect(record.remedies).to eq(2)
    expect(receipt.status).to eq(:succeeded)
    expect(receipt.recovered?).to be(true)
    expect(receipt.value!).to eq("T7-repaired-INTERIM-2")
    expect(receipt.failure_sources.map { |source| [source.stage, source.exception.class] }).to eq(
      [[:check, IOError], [:remedy, ArgumentError]]
    )
    expect(receipt.to_result).to eql(Dry::Monads::Success("T7-repaired-INTERIM-2"))

    record.discard_temporary_steps!

    expect(record.interim_credentials).to be_empty
    expect(record.formal_ids).to eq(["T7"])
    expect(record.next_number).to eq("NEXT-9")
    expect(record.branch_credential).to eq("BRANCH-CRED-OK")
    expect(receipt.failure_sources.last.credential).to eq("INTERIM-1")
  end
end
