require "execjs/runtime"
require "execjs/batch"
require "tmpdir"
require "json"

module ExecJS
  class ExternalRuntime < Runtime
    class Context < Runtime::Context
      def initialize(runtime, source = "", options = {})
        source = source.encode(Encoding::UTF_8)

        @runtime = runtime
        @source  = source
        @committed_source = ""

        # Test compile context source
        exec("")
      end

      def eval(source, options = {})
        source = source.encode(Encoding::UTF_8)

        if /\S/ =~ source
          exec("return eval(#{::JSON.generate("(#{source})")})")
        end
      end

      def exec(source, options = {})
        execute(source, options).first
      end

      def call(identifier, *args)
        eval "#{identifier}.apply(this, #{::JSON.generate(args)})"
      end

      def batch(*steps, &block)
        operations = ExecJS::Batch.collect(steps, &block)
        return ExecJS::BatchResult.new([], operations: []) if operations.empty?

        output, filename = execute("return #{batch_source(operations)}")
        kind, status, metadata, message, stack = output

        if kind == "batch" && status == "ok"
          commit(operations)
          ExecJS::BatchResult.new(
            metadata["results"],
            started_steps: metadata["started"],
            completed_steps: metadata["completed"],
            operations: operations
          )
        elsif kind == "batch" && status == "err"
          raise_batch_error(metadata, message, stack, filename, operations)
        else
          raise ExecJS::ProgramError, "invalid batch result: #{output.inspect}"
        end
      end
      alias call_group batch
      alias batch_call batch
      alias call_batch batch
      alias group batch
      alias group_call batch
      alias transaction batch
      alias sequence batch
      alias multi_call batch
      alias bulk_call batch

      protected
        def execute(source, options = {})
          source = source.encode(Encoding::UTF_8)
          source = source_with_context(source)
          source = @runtime.compile_source(source)

          tmpfile = write_to_tempfile(source)

          if ExecJS.cygwin?
            filepath = `cygpath -m #{tmpfile.path}`.rstrip
          else
            filepath = tmpfile.path
          end

          begin
            [extract_result(@runtime.exec_runtime(filepath), filepath), filepath]
          ensure
            File.unlink(tmpfile)
          end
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

        def extract_result(output, filename)
          status, value, stack = output.empty? ? [] : ::JSON.parse(output)
          if status == "ok"
            value
          else
            raise_error(value, stack, filename)
          end
        end

        def source_with_context(source)
          if @source.empty?
            [@committed_source, source].reject(&:empty?).join("\n")
          elsif @committed_source.empty?
            "#{@source}\n#{source}"
          else
            "#{@source}\n#{@committed_source}\n#{source}"
          end
        end

        def batch_source(operations)
          source = +"(function() {\n"
          source << "var __execjs_batch = {started: [], completed: [], results: []};\n"
          source << "try {\n"

          operations.each_with_index do |operation, index|
            source << "  __execjs_batch.started.push(#{index});\n"
            source << "  var __execjs_batch_result_#{index} = (#{operation.to_expression});\n"
            source << "  __execjs_batch.results.push(typeof __execjs_batch_result_#{index} === 'undefined' ? null : __execjs_batch_result_#{index});\n"
            source << "  __execjs_batch.completed.push(#{index});\n"
          end

          source << <<~JS
            } catch (__execjs_batch_error) {
              __execjs_batch.failed = __execjs_batch.started[__execjs_batch.started.length - 1];
              return ['batch', 'err', __execjs_batch, '' + __execjs_batch_error, __execjs_batch_error && __execjs_batch_error.stack];
            }
            return ['batch', 'ok', __execjs_batch];
          })()
          JS
        end

        def commit(operations)
          statements = operations.map(&:to_source).join("\n")
          if @committed_source.empty?
            @committed_source = statements
          else
            @committed_source = "#{@committed_source}\n#{statements}"
          end
        end

        def raise_batch_error(metadata, message, stack, filename, operations)
          error = build_error(message, stack, filename)
          error.extend(ExecJS::BatchError)
          error.instance_variable_set(:@step_index, metadata["failed"])
          error.instance_variable_set(:@started_steps, metadata["started"])
          error.instance_variable_set(:@completed_steps, metadata["completed"])
          error.instance_variable_set(:@results, metadata["results"])
          error.instance_variable_set(:@batch_metadata, metadata)
          error.instance_variable_set(:@operations, operations)
          cause = build_error(message, stack, filename)
          raise error, cause: cause
        end

        def build_error(value, stack, filename = nil)
          error_class = value =~ /SyntaxError:/ ? RuntimeError : ProgramError
          error = error_class.new(value)
          error.set_backtrace(format_stack(stack, filename) + caller)
          error
        end

        def raise_error(value, stack, filename)
          raise build_error(value, stack, filename)
        end

        def format_stack(stack, filename = nil)
          stack ||= ""
          real_filename = filename && begin
            File.realpath(filename)
          rescue Errno::ENOENT
            filename
          end
          filenames = [filename, real_filename].compact
          stack.split("\n").map do |line|
            line = line.sub(" at ", "")
            line = line.tr("\\", "/")
            filenames.each do |name|
              line = line.sub(name.tr("\\", "/"), "(execjs)")
            end
            line.strip
          end.tap do |lines|
            lines.reject! { |line| ["eval code", "eval code@", "eval@[native code]"].include?(line) }
            lines.shift unless lines[0].to_s.include?("(execjs)")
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
            File.open(path, 'wb') do |file|
              system(*command, out: file, err: [:child, :out])
            end
            output = File.open(path, 'rb', **@popen_options) { |f| f.read }
          ensure
            File.unlink(path) if path && File.exist?(path)
          end

          if $?.success?
            output
          else
            raise exec_runtime_error(output)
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
