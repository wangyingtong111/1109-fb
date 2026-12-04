require "execjs/runtime"
require "tmpdir"
require "json"
require "execjs/source_location"

module ExecJS
  class ExternalRuntime < Runtime
    class Context < Runtime::Context
      def initialize(runtime, source = "", options = {})
        @runtime = runtime
        @source_original = source
        @source_encoding = source.encoding || Encoding::UTF_8
        @source = source.encode(Encoding::UTF_8)
        @source_label = source_label(options)

        # Test compile context source
        exec("")
      end

      def eval(source, options = {})
        original_source = source
        original_encoding = source.encoding || Encoding::UTF_8
        source = source.encode(Encoding::UTF_8)
        options ||= {}

        if /\S/ =~ source
          eval_options = options.dup
          eval_options[:_execjs_eval_source] = source
          eval_options[:_execjs_eval_original_source] = original_source
          eval_options[:_execjs_eval_encoding] = original_encoding
          exec("return eval(#{::JSON.generate("(#{source})")})", eval_options)
        end
      end

      def exec(source, options = {})
        original_source = source
        original_encoding = source.encoding || Encoding::UTF_8
        source = source.encode(Encoding::UTF_8)
        options ||= {}

        merged_source = @source != "" ? "#{@source}\n#{source}" : source
        compiled_source = @runtime.compile_source(merged_source)
        source_map = build_source_map(
          merged_source, compiled_source, source,
          original_source, original_encoding, options
        )

        tmpfile = write_to_tempfile(compiled_source)

        if ExecJS.cygwin?
          filepath = `cygpath -m #{tmpfile.path}`.rstrip
        else
          filepath = tmpfile.path
        end

        begin
          runtime_output =
            begin
              @runtime.exec_runtime(filepath)
            rescue ExecJS::RuntimeError => error
              map_process_error!(error, source_map, filepath)
              raise
            end
          extract_result(runtime_output, filepath, source_map.applicable? ? source_map : nil)
        ensure
          File.unlink(tmpfile)
        end
      end

      def call(identifier, *args)
        eval "#{identifier}.apply(this, #{::JSON.generate(args)})", _execjs_adapter: true
      end

      protected
        LABEL_OPTION_KEYS = %i[filename label source_label source_name name].freeze

        def source_label(options, default = "(execjs)")
          options ||= {}
          LABEL_OPTION_KEYS.each do |key|
            value = options[key]
            return value.to_s unless value.nil? || value.to_s.empty?
          end
          default
        end

        def build_source_map(merged_source, generated_source, current_source,
                             original_current_source, current_encoding, options)
          source_map = ExecJS::SourceMap.new(merged_source, generated_source)

          if @source != ""
            source_map.add_segment(
              @source_label, @source, 0,
              original_source: @source_original,
              encoding: @source_encoding,
              kind: :user
            )
          end

          current_start = @source != "" ? @source.length + 1 : 0
          if options[:_execjs_eval_source]
            source_map.add_segment(
              "(execjs)", current_source, current_start,
              original_source: current_source,
              encoding: Encoding::UTF_8,
              kind: :runtime
            )
            source_map.add_eval_input(
              source_label(options),
              options[:_execjs_eval_source],
              encoding: options[:_execjs_eval_encoding] || Encoding::UTF_8,
              original_source: options[:_execjs_eval_original_source],
              kind: options[:_execjs_adapter] ? :runtime : :user
            )
          elsif !current_source.empty?
            source_map.add_segment(
              source_label(options), current_source, current_start,
              original_source: original_current_source,
              encoding: current_encoding,
              kind: :user
            )
          end

          source_map
        end

        def map_process_error!(error, source_map, filename)
          return error unless source_map.applicable?
          location = source_map.rewrite_diagnostic(error.message, filename)
          return error unless location

          backtrace = error.backtrace || []
          if backtrace.first.to_s.start_with?("(execjs):")
            backtrace = backtrace.drop(1)
          end
          error.source_locations = source_map.locations
          error.javascript_backtrace = error.message.to_s.split("\n")
          error.set_backtrace([location.to_backtrace_line("SyntaxError")] + backtrace)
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

        def extract_result(output, filename, source_map = nil)
          status, value, stack = output.empty? ? [] : ::JSON.parse(output)
          if status == "ok"
            value
          else
            stack ||= ""

            if source_map
              report = source_map.rewrite_stack(stack, filename)
              error_class = value =~ /SyntaxError:/ ? RuntimeError : ProgramError
              error = error_class.new(value)
              error.source_locations = report.locations
              error.javascript_backtrace = report.raw_frames
              error.set_backtrace(report.backtrace_lines + caller)
              raise error
            end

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
            raise error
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

      if ExecJS.windows?
        def exec_runtime(filename)
          path = Dir::Tmpname.create(['execjs', 'json']) {}
          begin
            command = binary.split(" ") << filename
            stderr_output = `#{shell_escape(*command)} 2>&1 > #{path}`
            output = File.open(path, 'rb', **@popen_options) { |f| f.read }
          ensure
            File.unlink(path) if path
          end

          if $?.success?
            output
          else
            raise exec_runtime_error("#{stderr_output}#{output}")
          end
        end

        def shell_escape(*args)
          # see http://technet.microsoft.com/en-us/library/cc723564.aspx#XSLTsection123121120120
          args.map { |arg|
            arg = %Q("#{arg.gsub('"','""')}") if arg.match(/[&|()<>^ "]/)
            arg
          }.join(" ")
        end
      elsif RUBY_ENGINE == 'jruby'
        require 'shellwords'

        def exec_runtime(filename)
          command = "#{Shellwords.join(binary.split(' ') << filename)}"
          io = IO.popen(command, **@popen_options)
          output = io.read
          io.close

          if $?.success?
            output
          else
            raise exec_runtime_error(output)
          end
        end
      else
        def exec_runtime(filename)
          io = IO.popen(binary.split(' ') << filename, **@popen_options)
          output = io.read
          io.close

          if $?.success?
            output
          else
            raise exec_runtime_error(output)
          end
        end
      end
      # Internally exposed for Context.
      public :exec_runtime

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
