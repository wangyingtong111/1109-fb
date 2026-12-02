# frozen_string_literal: true

require 'test_helper'

class ParseCheckerUnitTest < Minitest::Test
  include Liquid

  def setup
    @partials = {
      'A' => "A line one\n{{ foo | }}\n",
      'B' => "B line one\n{{ bar | }}\n",
    }
    @file_system = StubFileSystem.new(@partials)
    @environment = Liquid::Environment.build(file_system: @file_system)
  end

  def build_checker(**options)
    Liquid::ParseChecker.new(environment: @environment, **options)
  end

  def test_clean_template_has_no_findings
    clean_partials = StubFileSystem.new('A' => 'perfectly fine')
    checker = Liquid::ParseChecker
      .new(environment: Liquid::Environment.build(file_system: clean_partials))
      .check("{% render 'A' %}")

    assert_predicate(checker, :ok?)
    assert_empty(checker.findings)
  end

  def test_reports_each_independent_fragment_location
    source = "header\n{% render 'A' %}\nbody\n{% render 'B' %}\n"
    checker = build_checker.check(source, name: 'main')

    refute_predicate(checker, :ok?)
    assert_equal(%w[A B], checker.findings.map(&:template_name))
    assert_equal([2, 2], checker.findings.map(&:line_number))
  end

  def test_each_finding_keeps_its_reference_in_the_main_template
    source = "header\n{% render 'A' %}\nbody\n{% render 'B' %}\n"
    checker = build_checker.check(source, name: 'main')

    refs = checker.findings.map { |f| [f.reference.template_name, f.reference.line_number] }
    assert_equal([['A', 2], ['B', 4]], refs)

    chains = checker.findings.map { |f| f.reference_chain.map { |r| [r.template_name, r.line_number] } }
    assert_equal([[['A', 2]], [['B', 4]]], chains)
  end

  def test_fixing_one_fragment_keeps_reporting_the_other
    @partials['A'] = "A line one\nall good now\n"
    source = "header\n{% render 'A' %}\nbody\n{% render 'B' %}\n"
    checker = build_checker.check(source)

    assert_equal(['B'], checker.findings.map(&:template_name))
    assert_equal(2, checker.findings.first.line_number)
    assert_equal('B', checker.findings.first.reference.template_name)
  end

  def test_reused_file_is_parsed_once_but_every_reference_is_traceable
    file_system = StubFileSystem.new('S' => "shared\n{{ x | }}\n")
    environment = Liquid::Environment.build(file_system: file_system)
    source = "one\n{% render 'S' %}\nthree\n{% render 'S' %}\n"

    checker = Liquid::ParseChecker.new(environment: environment).check(source)

    assert_equal(1, file_system.file_read_count)
    assert_equal(2, checker.findings.size)
    assert_equal([2, 4], checker.findings.map { |f| f.reference.line_number })
    assert(checker.findings.all? { |f| f.template_name == 'S' })
  end

  def test_never_renders_a_template
    exploding_filters = Module.new do
      def boom(_input)
        raise 'filter must not execute during a parse-only check'
      end
    end
    file_system = StubFileSystem.new(
      'boom' => "{{ 'value' | boom }}",
    )
    environment = Liquid::Environment.build(file_system: file_system)
    environment.register_filter(exploding_filters)

    checker = Liquid::ParseChecker.new(environment: environment)
      .check("before\n{% render 'boom' %}")

    assert_predicate(checker, :ok?)

    # Sanity check: the same fragment does raise when actually rendered.
    assert_raises(RuntimeError) do
      Liquid::Template.parse(
        "{{ 'value' | boom }}",
        environment: environment,
        error_mode: :strict,
      ).render!
    end
  end

  def test_missing_template_reports_its_actual_declaration_location
    file_system = MissingTemplateFileSystem.new
    environment = Liquid::Environment.build(file_system: file_system)
    source = "line one\nline two\n{% render 'ghost' %}\n"

    checker = Liquid::ParseChecker.new(environment: environment).check(source, name: 'main')
    finding = checker.findings.first

    assert_kind_of(Liquid::FileSystemError, finding.error)
    assert_equal('ghost', finding.template_name)
    assert_nil(finding.line_number)
    assert_equal(3, finding.reference.line_number)
    assert_equal('ghost', finding.reference.template_name)
  end

  def test_nested_reference_chain_is_recorded
    file_system = StubFileSystem.new(
      'P' => "parent\n{% render 'Q' %}",
      'Q' => "child\n{{ q | }}\n",
    )
    environment = Liquid::Environment.build(file_system: file_system)

    checker = Liquid::ParseChecker.new(environment: environment)
      .check("top\n{% render 'P' %}", name: 'top')
    finding = checker.findings.first

    assert_equal('Q', finding.template_name)
    assert_equal(2, finding.line_number)
    assert_equal([['P', 2], ['Q', 2]],
      finding.reference_chain.map { |r| [r.template_name, r.line_number] })
  end

  def test_recursive_references_do_not_loop_forever
    file_system = StubFileSystem.new('loop' => "{% render 'loop' %}")
    environment = Liquid::Environment.build(file_system: file_system)

    checker = Liquid::ParseChecker.new(environment: environment).check("{% render 'loop' %}")

    assert_predicate(checker, :ok?)
    assert_equal(1, file_system.file_read_count)
  end

  def test_broken_main_template_is_reported_without_a_reference
    checker = build_checker.check("good line\n{{ oops | }}", name: 'broken-main')
    finding = checker.findings.first

    assert_equal('broken-main', finding.template_name)
    assert_equal(2, finding.line_number)
    assert_empty(finding.reference_chain)
    assert_nil(finding.reference)
  end

  def test_state_does_not_leak_between_checks
    broken = Liquid::ParseChecker.new(environment: @environment).check("{% render 'A' %}")
    clean_fs = StubFileSystem.new('A' => 'fine')
    clean_env = Liquid::Environment.build(file_system: clean_fs)
    clean = Liquid::ParseChecker.new(environment: clean_env).check("{% render 'A' %}")

    refute_predicate(broken, :ok?)
    assert_equal(1, broken.findings.size)
    assert_predicate(clean, :ok?)
    assert_empty(clean.findings)
  end

  def test_respects_the_configured_error_mode
    lax_fs = StubFileSystem.new('A' => "{{ foo | }}")
    lax_env = Liquid::Environment.build(file_system: lax_fs)

    strict = Liquid::ParseChecker.new(environment: lax_env, error_mode: :strict).check("{% render 'A' %}")
    lax = Liquid::ParseChecker.new(environment: lax_env, error_mode: :lax).check("{% render 'A' %}")

    refute_predicate(strict, :ok?)
    assert_predicate(lax, :ok?)
  end

  def test_honors_a_custom_locale
    Dir.mktmpdir do |dir|
      locale_path = File.join(dir, 'custom_locale.yml')
      File.write(locale_path, <<~YAML)
        ---
        errors:
          syntax:
            tag_termination: "CUSTOM TERMINATION MESSAGE"
            variable_termination: "CUSTOM VARIABLE MESSAGE"
      YAML

      partials = StubFileSystem.new('A' => "{% oops ")
      environment = Liquid::Environment.build(file_system: partials)
      locale = Liquid::I18n.new(locale_path)

      checker = Liquid::ParseChecker.new(environment: environment, locale: locale)
        .check("{% render 'A' %}")

      refute_predicate(checker, :ok?)
      assert_match(/CUSTOM TERMINATION MESSAGE/, checker.findings.first.message)
    end
  end

  def test_template_class_entry_point
    checker = Liquid::Template.check(
      "header\n{% render 'A' %}\nbody\n{% render 'B' %}\n",
      environment: @environment,
    )

    assert_instance_of(Liquid::ParseChecker, checker)
    assert_equal(%w[A B], checker.findings.map(&:template_name))
  end

  class MissingTemplateFileSystem
    def read_template_file(template_name)
      raise Liquid::FileSystemError, "No such template '#{template_name}'"
    end
  end
end
