# MemoryProf

MemoryProf tracks memory usage during your test suite run, and can help to detect test examples and groups that cause memory spikes. Memory profiling supports the following metrics: RSS, allocations and GC time.

Example output:

```sh
[TEST PROF INFO] MemoryProf results

Final RSS: 673KB

Top 5 groups (by RSS):

AnswersController (./spec/controllers/answers_controller_spec.rb:3) – +80KB (13.50%)
QuestionsController (./spec/controllers/questions_controller_spec.rb:3) – +32KB  (9.08%)
CommentsController (./spec/controllers/comments_controller_spec.rb:3) – +16KB (3.27%)

Top 5 examples (by RSS):

destroys question (./spec/controllers/questions_controller_spec.rb:38) – +144KB (24.38%)
change comments count (./spec/controllers/comments_controller_spec.rb:7) – +120KB (20.00%)
change Votes count (./spec/shared_examples/controllers/voted_examples.rb:23) – +90KB (16.36%)
change Votes count (./spec/shared_examples/controllers/voted_examples.rb:23) – +64KB (12.86%)
fails (./spec/shared_examples/controllers/invalid_examples.rb:3) – +32KB (5.00%)
```

The output shows the amount of memory used by each example and top-level example group (typically, a test file).

## Concurrent examples

MemoryProf also supports examples that are active at the same time in the same process. The sample
timeline is split into intervals: an interval with a single running example is attributed to that
example, while an interval with multiple running examples is reported as a shared interval.

For example, if the process RSS starts at 100 and examples A and B overlap:

```text
t0: A starts      100
t1: B starts      110
t2: A finishes    120
t3: B finishes    130
```

The report contains A's exclusive interval (`+10`), B's exclusive interval (`+10`), and the shared
A/B interval (`+10`). The overall RSS increase is `+30`; the shared `+10` is not attributed to A or
B and is not counted twice. Shared intervals include the identifiers of the examples that were
running during the interval, and every sample includes the examples that were running when it was
taken. Decreases are reported with the before/after samples instead of being attributed to the
example that happened to finish at that moment.

## Instructions

To activate MemoryProf with:

### RSpec

Use `TEST_MEM_PROF` environment variable to set which metric to use:

```sh
TEST_MEM_PROF='rss' rspec ...
TEST_MEM_PROF='alloc' rake rspec ...
TEST_MEM_PROF='gc' rake rspec ...
```

### Minitest

In Minitest 6+, you must first activate TestProf plugin by adding `Minitest.load :test_prof` in your test helper.

Use `TEST_MEM_PROF` environment variable to set which metric to use:

```sh
TEST_MEM_PROF='rss' rake test
TEST_MEM_PROF='alloc' rake test
TEST_MEM_PROF='gc' rake test
```

or use CLI options as well:

```sh
# Run a specific file using CLI option
ruby test/my_super_test.rb --mem-prof=rss

# Show the list of possible options:
ruby test/my_super_test.rb --help
```

## Configuration

By default, MemoryProf tracks the top 5 examples and groups that use the largest amount of memory.
You can set how many examples/groups to display with the option:

```sh
TEST_MEM_PROF='rss' TEST_MEM_PROF_COUNT=10 rspec ...
```

or with CLI options for Minitest:

```sh
# Run a specific file using CLI option
ruby test/my_super_test.rb --mem-prof=rs --mem-prof-top-count=10
```

## Supported Ruby Engines & OS

Currently the allocation mode is not supported for JRuby.

Since RSS depends on the OS, MemoryProf uses different tools to retrieve it:

* Linux – `/proc/$pid/statm` file,
* macOS, Solaris, BSD – `ps`,
* Windows – `Get-Process`, requires PowerShell to be installed.
