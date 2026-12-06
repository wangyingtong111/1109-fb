require "execjs/runtime"
require "tmpdir"
require "json"

module ExecJS
  class ExternalRuntime < Runtime
    # Outcome of a single adapter process.
    #
    # +output+ holds everything written to stdout/stderr (the adapter's logs),
    # +result+ holds the payload delivered through the dedicated result channel
    # (or +nil+ when the adapter never used it) and +status+ is the real
    # Process::Status of the process.
    Run = Struct.new(:output, :result, :status)

    class Context < Runtime::Context
      def initialize(runtime, source = "", options = {})
        source = source.encode(Encoding::UTF_8)

        @runtime = runtime
        @source  = source

        # Test compile context source. This only surfaces explicit program
        # errors (for example a syntax error); it never validates the result
        # channel, which is the responsibility of the value/result entries.
        check_compile
      end

      def eval(source, options = {})
        source = source.encode(Encoding::UTF_8)

        if /\S/ =~ source
          exec("return eval(#{::JSON.generate("(#{source})")})")
        end
      end

      def exec(source, options = {})
        source = source.encode(Encoding::UTF_8)
        source = "#{@source}\n#{source}" if @source != ""
        source = @runtime.compile_source(source)

        tmpfile = write_to_tempfile(source)

        if ExecJS.cygwin?
          filepath = `cygpath -m #{tmpfile.path}`.rstrip
        else
          filepath = tmpfile.path
        end

        begin
          output = @runtime.exec_runtime(filepath)
          extract_result(output, filepath)
        ensure
          File.unlink(tmpfile)
        end
      end

      def exec_result(source, options = {})
        source = source.encode(Encoding::UTF_8)
        source = "#{@source}\n#{source}" if @source != ""
        source = @runtime.compile_source(source)

        tmpfile = write_to_tempfile(source)

        if ExecJS.cygwin?
          filepath = `cygpath -m #{tmpfile.path}`.rstrip
        else
          filepath = tmpfile.path
        end

        begin
          run = @runtime.exec_runtime_with_result(filepath)
          build_result(run, filepath)
        ensure
          File.unlink(tmpfile)
        end
      end

      def call(identifier, *args)
        eval "#{identifier}.apply(this, #{::JSON.generate(args)})"
      end

      protected
        def check_compile
          source = @runtime.compile_source(@source)
          tmpfile = write_to_tempfile(source)
          filepath = tmpfile.path

          begin
            run = @runtime.exec_runtime_with_result(filepath)
            unless run.status.success?
              raise @runtime.send(:exec_runtime_error, run.output)
            end

            envelope = parse_envelope(run.result || run.output)
            status, value, stack = envelope
            raise program_error(value, stack, filepath) if status == "err"
          ensure
            File.unlink(tmpfile)
          end
        end

        # Lenient envelope parsing used by the compile check. A disconnected or
        # malformed result is ignored here; the result entry reports it later.
        def parse_envelope(payload)
          return [] if payload.nil? || payload.empty?
          parsed = ::JSON.parse(payload)
          parsed.is_a?(Array) ? parsed : [parsed]
        rescue ::JSON::JSONError
          []
        end

        # See Tempfile.create on Ruby 2.1
        def create_tempfile(basename)
          tmpfile = nil
          Dir::Tmpname.create(basename) do |tmpname|
            mode    = File::WRONLY | File::CREAT | File::EXCL
            tmpfile = File.open(tmpname, mode, 0600)
          end
          tmpfile
        end

        def write_to_tempfile(contents)
          tmpfile = create_tempfile(['execjs', '.js'])
          tmpfile.write(contents)
          tmpfile.close
          tmpfile
        end

        def build_result(run, filename)
          logs = split_logs(run.output)

          status, value, stack = read_result(run)

          if status == "ok"
            Result.new(value, logs, run.status)
          else
            raise program_error(value, stack, filename)
          end
        end

        def read_result(run)
          channel = run.result

          if channel.nil?
            raise ExecJS::ResultError,
              "expected a result but the adapter wrote nothing (process exited #{run.status.exitstatus.inspect})"
          end

          unless channel.valid_encoding?
            raise ExecJS::ResultError,
              "the result stream was disconnected and returned malformed output"
          end

          begin
            parsed = ::JSON.parse(channel)
          rescue ::JSON::JSONError
            raise ExecJS::ResultError,
              "the result stream was disconnected before a complete result was delivered"
          end

          parsed = [parsed] unless parsed.is_a?(Array)
          parsed
        end

        def program_error(value, stack, filename)
          stack ||= ""
          real_filename = File.realpath(filename)
          stack = stack.split("\n").map do |line|
            line.sub(" at ", "")
                .sub(real_filename, "(execjs)")
                .sub(filename, "(execjs)")
                .strip
          end
          stack.reject! { |line| ["eval code", "eval code@", "eval@[native code]"].include?(line) }
          stack.shift unless stack[0].to_s.include?("(execjs)")
          error_class = value =~ /SyntaxError:/ ? RuntimeError : ProgramError
          error = error_class.new(value)
          error.set_backtrace(stack + caller)
          error
        end

        def split_logs(output)
          return [] if output.nil? || output.empty?
          lines = output.split("\n", -1)
          lines.pop if lines.last == ""
          lines
        end

        def extract_result(output, filename)
          status, value, stack = output.empty? ? [] : ::JSON.parse(output)
          if status == "ok"
            value
          else
            raise program_error(value, stack, filename)
          end
        end
    end

    attr_reader :name

    def initialize(options)
      @name        = options[:name]
      @command     = options[:command]
      @runner_path = options[:runner_path]
      @encoding    = options[:encoding]
      @deprecated  = !!options[:deprecated]
      @binary      = nil

      @popen_options = {}
      @popen_options[:external_encoding] = @encoding if @encoding
      @popen_options[:internal_encoding] = ::Encoding.default_internal || 'UTF-8'

      if @runner_path
        instance_eval <<~RUBY, __FILE__, __LINE__
          def compile_source(source)
            <<-RUNNER
            #{IO.read(@runner_path)}
            RUNNER
          end
        RUBY
      end
    end

    def available?
      require 'json'
      binary ? true : false
    end

    def deprecated?
      @deprecated
    end

    private
      def binary
        @binary ||= which(@command)
      end

      def locate_executable(command)
        commands = Array(command)
        if ExecJS.windows? && File.extname(command) == ""
          ENV['PATHEXT'].split(File::PATH_SEPARATOR).each { |p|
            commands << (command + p)
          }
        end

        commands.find { |cmd|
          if File.executable? cmd
            cmd
          else
            path = ENV['PATH'].split(File::PATH_SEPARATOR).find { |p|
              full_path = File.join(p, cmd)
              File.executable?(full_path) && File.file?(full_path)
            }
            path && File.expand_path(cmd, path)
          end
        }
      end

    protected

      def json2_source
        @json2_source ||= IO.read(ExecJS.root + "/support/json2.js")
      end

      def encode_source(source)
        encoded_source = encode_unicode_codepoints(source)
        ::JSON.generate("(function(){ #{encoded_source} })()")
      end

      def encode_unicode_codepoints(str)
        str.gsub(/[\u0080-\uffff]/) do |ch|
          "\\u%04x" % ch.codepoints.to_a
        end
      end

      # Spawns the adapter, capturing its stdout/stderr into a log file and
      # opening a dedicated result file whose path is handed to the adapter
      # through EXECJS_RESULT_PATH. Returns a Run describing the real outcome.
      #
      # Using files (rather than an extra pipe) keeps the result channel
      # independent of the log stream on every platform, including Windows, so
      # JSON emitted purely as log output can never be mistaken for a result.
      def run_process(filename)
        output_path = make_tempname(['execjs', 'log'])
        result_path = make_tempname(['execjs', 'result'])

        command = binary.split(" ") << filename
        begin
          output_file = File.open(output_path, 'wb')
          pid = spawn(
            { "EXECJS_RESULT_PATH" => result_path },
            *command,
            out: output_file,
            err: [:child, :out]
          )
          Process.wait(pid)
          status = $?
        ensure
          output_file&.close
        end

        output = read_capture(output_path)
        result = read_capture(result_path)

        Run.new(output, result, status)
      ensure
        File.unlink(output_path) if output_path && File.exist?(output_path)
        File.unlink(result_path) if result_path && File.exist?(result_path)
      end

      # Backwards-compatible entry used by the value-only Context#exec path.
      # Raises on a failed process exactly like the historical behavior.
      def exec_runtime(filename)
        run = run_process(filename)

        if run.status.success?
          # Adapters that predate the result channel still print the result as
          # the single line of stdout; surface that untouched output.
          run.result || run.output
        else
          raise exec_runtime_error(run.output)
        end
      end

      # Internally exposed for Context.
      public :exec_runtime

      # Used by the result-aware Context#exec_result path.
      def exec_runtime_with_result(filename)
        run_process(filename)
      end
      public :exec_runtime_with_result

      def make_tempname(suffix)
        Dir::Tmpname.create(suffix) {}
      end

      def read_capture(path)
        return nil unless File.exist?(path)
        File.open(path, 'rb', **@popen_options) { |file| file.read }
      end

      def exec_runtime_error(output)
        error = RuntimeError.new(output)
        lines = output.split("\n")
        lineno = lines[0][/:(\d+)$/, 1] if lines[0]
        lineno ||= 1
        error.set_backtrace(["(execjs):#{lineno}"] + caller)
        error
      end

      def which(command)
        Array(command).find do |name|
          name, args = name.split(/\s+/, 2)
          path = locate_executable(name)

          next unless path

          args ? "#{path} #{args}" : path
        end
      end
  end
end
