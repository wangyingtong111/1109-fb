require "digest"
require "fileutils"
require "json"

#
# Persisted record of the inputs that determine a recipe's `configure` result,
# the computed configure options, and whether the configure and compile phases
# actually completed successfully.
#
# A recipe that declares no configure inputs keeps the historical timestamp
# based behaviour; recipes that do declare inputs get content based verification
# that is immune to preserved modification times and equal file lengths.
#
class MiniPortileBuildState
  # the build was never attempted or no persisted state can be found
  UNKNOWN = "unknown".freeze

  # the inputs and options match a record that completed successfully
  REUSABLE = "reusable".freeze

  # at least one declared input (or the configure options) has changed
  INPUT_CHANGED = "input_changed".freeze

  # the previous attempt did not complete successfully
  FAILED = "failed".freeze

  # an input changed while the previous attempt was running
  DIRTY = "dirty".freeze

  STATUSES = [UNKNOWN, REUSABLE, INPUT_CHANGED, FAILED, DIRTY].freeze

  attr_reader :path

  def initialize(path, inputs: [], options: "")
    @path = path
    @declared_inputs = Array(inputs).map { |input| File.expand_path(input) }.uniq
    @current_options = options.to_s
    @record = load
  end

  def declared_inputs?
    !@declared_inputs.empty?
  end

  # content digest of the declared inputs as they are right now
  def current_inputs
    snapshot(@declared_inputs)
  end

  def current_options
    @current_options
  end

  #
  # Verify the configure phase. Returns a two element array whose first item is
  # a boolean telling the caller whether configure has to run again and whose
  # second item is a Hash describing why (see #explain).
  #
  def configure_stale?
    [!configure_reusable?, explain(:configure)]
  end

  def configure_reusable?
    explain(:configure)[:status] == REUSABLE
  end

  #
  # Verify the compile phase independently so a successful configure cannot be
  # mistaken for a successful build.
  #
  def compile_stale?
    [!compile_reusable?, explain(:compile)]
  end

  def compile_reusable?
    explain(:compile)[:status] == REUSABLE
  end

  #
  # Detailed verdict for a phase. The returned Hash always contains:
  #
  #   :phase   - :configure or :compile
  #   :status  - one of the STATUSES constants
  #   :reason  - a short, machine readable explanation
  #   :details - human readable details, including the offending input path
  #
  def explain(phase)
    record_phase = @record[phase.to_s] || {}

    unless @record.any?
      return verdict(phase, UNKNOWN, "no_record", "no build state has been recorded yet")
    end

    unless %w[options inputs].all? { |key| @record.key?(key) }
      return verdict(phase, UNKNOWN, "incomplete_record", "the build state record is incomplete")
    end

    # inputs as they were when this phase was entered
    starting_inputs = normalized(@record["inputs"])

    # inputs as they were when this phase finished
    finished_inputs = normalized(record_phase["inputs"] || starting_inputs)

    now = snapshot(starting_inputs.map { |entry| entry["path"] })

    if record_phase.empty?
      return verdict(
        phase,
        UNKNOWN,
        "#{phase}_not_run",
        "the #{phase} phase has not run yet"
      )
    end

    unless record_phase["status"] == "success"
      return verdict(
        phase,
        FAILED,
        "#{phase}_failed",
        "the previous #{phase} did not complete successfully",
        record_phase
      )
    end

    # a change observed while the phase ran means the inputs moved during
    # execution, even if they were restored to the starting values afterwards
    if record_phase["changed_mid_phase"] || finished_inputs != starting_inputs
      return verdict(
        phase,
        DIRTY,
        "inputs_changed_during_#{phase}",
        "a declared input changed while #{phase} was running",
        "at_start" => starting_inputs,
        "at_finish" => finished_inputs
      )
    end

    if @current_options != @record["options"]
      return verdict(
        phase,
        INPUT_CHANGED,
        "options_changed",
        "the computed configure options have changed",
        "expected" => @record["options"],
        "current" => @current_options
      )
    end

    changed_now = starting_inputs.reject do |entry|
      current_entry = now.find { |candidate| candidate["path"] == entry["path"] }
      current_entry && current_entry["digest"] == entry["digest"]
    end
    unless changed_now.empty?
      detail = changed_now.first
      return verdict(
        phase,
        INPUT_CHANGED,
        "input_changed",
        "declared input '#{detail["path"]}' has changed",
        detail
      )
    end

    verdict(phase, REUSABLE, "up_to_date", "the recorded #{phase} result is reusable")
  end

  #
  # Persist the inputs and options the configure phase is about to run with,
  # and mark the phase as in progress. Written before configure starts so a
  # failure leaves an explicit, non-reusable record.
  #
  def begin_configure
    @record["options"] = @current_options
    @record["inputs"] = current_inputs
    @record["configure"] = {
      "status" => "running",
      "inputs" => @record["inputs"]
    }
    save
  end

  def finish_configure(success)
    @record["configure"] = {
      "status" => success ? "success" : "failed",
      "inputs" => current_inputs,
      "changed_mid_phase" => !!@record.dig("configure", "changed_mid_phase")
    }
    save
  end

  def begin_compile
    # refresh the baseline so the compile phase is judged against the inputs
    # present when compilation starts, not those captured at configure time
    @record["inputs"] = current_inputs
    @record["compile"] = {
      "status" => "running",
      "inputs" => current_inputs
    }
    save
  end

  #
  # Capture the inputs while the phase command is running. Any difference from
  # the phase's starting inputs is remembered even if the file is restored
  # before the phase finishes.
  #
  def note_phase_activity(phase, observed_inputs = current_inputs)
    phase_record = @record[phase.to_s]
    return unless phase_record && phase_record["status"] == "running"

    if digest_map(observed_inputs) != digest_map(@record["inputs"] || [])
      phase_record["changed_mid_phase"] = true
      save
    end
  end

  def finish_compile(success)
    @record["compile"] = {
      "status" => success ? "success" : "failed",
      "inputs" => current_inputs,
      "changed_mid_phase" => !!@record.dig("compile", "changed_mid_phase")
    }
    save
  end

  def reset!
    @record = {}
    FileUtils.rm_f(@path)
  end

  private

  def load
    return {} unless File.file?(@path)

    JSON.parse(File.read(@path))
  rescue JSON::ParserError
    {}
  end

  def save
    FileUtils.mkdir_p(File.dirname(@path))
    File.open(@path, "w") { |file| file.write(JSON.generate(@record)) }
  end

  def snapshot(paths)
    normalized(paths.map { |input| build_entry(input) })
  end

  def build_entry(path)
    entry = {"path" => path}
    if File.file?(path)
      entry["digest"] = Digest::SHA256.file(path).hexdigest
    else
      entry["digest"] = nil
      entry["missing"] = true
    end
    entry
  end

  def normalized(entries)
    Array(entries).map(&:dup).sort_by { |entry| entry["path"] }
  end

  def digest_map(entries)
    normalized(entries).each_with_object({}) do |entry, map|
      map[entry["path"]] = entry["digest"]
    end
  end

  def verdict(phase, status, reason, detail_message, details = nil)
    {
      :phase => phase,
      :status => status,
      :reason => reason,
      :message => detail_message,
      :details => details
    }
  end
end
