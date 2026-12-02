require_relative "../spec_helper"

describe "pass plugin" do 
  it "skips the current block if pass is called" do
    app(:pass) do |r|
      r.root do
        r.pass if env['FOO'] == 'true'
        'root'
      end

      r.on :id do |id|
        r.pass if id == 'foo'
        id
      end

      r.on :x, :y do |x, y|
        x + y
      end
    end

    body.must_equal 'root'
    status('FOO'=>'true').must_equal 404
    body("/a").must_equal 'a'
    body("/a/b").must_equal 'a'
    body("/foo/a").must_equal 'fooa'
    body("/foo/a/b").must_equal 'fooa'
    status("/foo").must_equal 404
  end

  it "works with hash_branches and hash_paths" do
    app(:bare) do
      plugin :pass
      plugin :hash_branches
      plugin :hash_paths

      hash_branch("a", &:pass)
      hash_path("/b", &:pass)

      route do |r|
        r.hash_branches
        r.hash_paths
        r.remaining_path
      end
    end

    body('/b').must_equal '/b'
    body('/a').must_equal '/a'
    body('/a/b').must_equal '/a/b'
  end

  it "works with optimized_segment_matchers and optimized_string_matchers" do
    app(:bare) do
      plugin :pass
      plugin :optimized_segment_matchers
      plugin :optimized_string_matchers
      route do|r|
        res = String.new
        r.is_segment do |s|
          res << 'i' << s << "-"
          r.pass
        end
        r.on_segment do |s|
          res << 'o' << s << "-"
          r.pass
        end
        r.is_exactly('d') do
          res << 'xd'
          r.pass
        end
        r.on_branch('c') do
          res << 'xc'
          r.pass
        end
        res
      end
    end

    body.must_equal ''
    body("/a").must_equal 'ia-oa-'
    body("/a/b").must_equal 'oa-'
    body("/c").must_equal 'ic-oc-xc'
    body("/d").must_equal 'id-od-xd'
  end

  it "rolls back response changes made by the passed block with rollback option" do
    app(:bare) do
      plugin :pass, rollback: true

      route do |r|
        response['group'] = 'books'

        r.on 'report' do
          response.write 'draft'
          response['candidate'] = '1'
          response.status = 201
          r.pass
        end

        'final'
      end
    end

    body('/report').must_equal 'final'
    status('/report').must_equal 200
    header('group', '/report').must_equal 'books'
    header('candidate', '/report').must_be_nil
    header('content-length', '/report').must_equal '5'
  end

  it "supports nested blocks with rollback option" do
    app(:bare) do
      plugin :pass, rollback: true

      route do |r|
        response['group'] = 'books'

        r.on 'a' do
          response.write 'outer'
          r.on 'b' do
            response.write 'inner'
            response['inner'] = '1'
            r.pass
          end
          response.write 'after-inner'
          r.pass if response['inner'].nil?
          'kept'
        end

        'final'
      end
    end

    body('/a/b').must_equal 'final'
    header('group', '/a/b').must_equal 'books'
    header('inner', '/a/b').must_be_nil
    header('content-length', '/a/b').must_equal '5'
  end

  it "only rolls back the inner block when inner block passes with rollback option" do
    app(:bare) do
      plugin :pass, rollback: true

      route do |r|
        r.on 'a' do
          response.write 'outer'
          r.on 'b' do
            response.write 'inner'
            r.pass
          end
          response.write '-kept'
          'done'
        end
        'final'
      end
    end

    body('/a/b').must_equal 'outer-kept'
  end

  it "does not roll back when the block halts with rollback option" do
    app(:bare) do
      plugin :pass, rollback: true
      plugin :halt

      route do |r|
        r.on 'report' do
          response.write 'draft'
          r.halt(403, 'halted')
        end

        'final'
      end
    end

    status('/report').must_equal 403
    body('/report').must_equal 'drafthalted'
  end

  it "keeps response changes made by the passed block without rollback option" do
    app(:pass) do |r|
      response['group'] = 'books'

      r.on 'report' do
        response.write 'draft'
        response['candidate'] = '1'
        r.pass
      end

      'final'
    end

    body('/report').must_equal 'draft'
    header('group', '/report').must_equal 'books'
    header('candidate', '/report').must_equal '1'
  end

  it "passes business errors to error_handler without rolling back with rollback option" do
    app(:bare) do
      plugin :pass, rollback: true
      plugin :error_handler do |e|
        response['error'] = e.message
        'error'
      end

      route do |r|
        response['group'] = 'books'

        r.on 'report' do
          response.write 'draft'
          raise 'business'
        end

        'final'
      end
    end

    status('/report').must_equal 500
    body('/report').must_equal 'error'
    header('error', '/report').must_equal 'business'
  end

  it "supports staging option as alias for rollback option" do
    app(:bare) do
      plugin :pass, staging: true

      route do |r|
        r.on 'report' do
          response.write 'draft'
          r.pass
        end

        'final'
      end
    end

    body('/report').must_equal 'final'
  end
end
