# frozen_string_literal: true

describe 'parameter overrides' do
  def app
    subject
  end

  describe 'a version overriding a reused parameter group' do
    subject(:app) do
      Class.new(Grape::API) do
        format :json

        helpers do
          params :shared do
            optional :ref, type: Integer
            optional :note, type: String
          end
        end

        version 'v1' do
          params { use :shared }
          get '/item' do
            { ref: params[:ref], note: params[:note] }
          end
        end

        version 'v2' do
          params do
            use :shared
            optional :ref, type: String, override: true
          end
          get '/item' do
            { ref: params[:ref], note: params[:note] }
          end
        end
      end
    end

    it 'keeps the old coercion in the old version' do
      get '/v1/item?ref=007&note=legacy'

      expect(JSON.parse(last_response.body)).to eq('ref' => 7, 'note' => 'legacy')
    end

    it 'uses the override in the new version and inherits the other parameters' do
      get '/v2/item?ref=007&note=current'

      expect(JSON.parse(last_response.body)).to eq('ref' => '007', 'note' => 'current')
    end

    it 'still uses the old rules after the new version has been defined' do
      get '/v2/item?ref=007'
      get '/v1/item?ref=007'

      expect(JSON.parse(last_response.body)).to eq('ref' => 7, 'note' => nil)
    end
  end

  describe 'the override declaration form' do
    subject(:app) do
      Class.new(Grape::API) do
        format :json
        params do
          optional :ref, type: Integer
        end

        version 'legacy' do
          get('/item') { { ref: params[:ref] } }
        end

        version 'current' do
          params { override :ref, type: String }
          get('/item') { { ref: params[:ref] } }
        end
      end
    end

    it 'replaces only the named parameter' do
      get '/legacy/item?ref=007'
      expect(JSON.parse(last_response.body)).to eq('ref' => 7)

      get '/current/item?ref=007'
      expect(JSON.parse(last_response.body)).to eq('ref' => '007')
    end
  end

  describe 'a params block declared as overrides' do
    subject(:app) do
      Class.new(Grape::API) do
        format :json
        params { optional :ref, type: Integer }

        version 'v1' do
          get('/item') { { ref: params[:ref] } }
        end

        version 'v2' do
          params(override: true) { optional :ref, type: String }
          get('/item') { { ref: params[:ref] } }
        end
      end
    end

    it 'applies every declaration in the block as an override' do
      get '/v1/item?ref=007'
      expect(JSON.parse(last_response.body)).to eq('ref' => 7)

      get '/v2/item?ref=007'
      expect(JSON.parse(last_response.body)).to eq('ref' => '007')
    end
  end

  describe 'use with an override map' do
    subject(:app) do
      Class.new(Grape::API) do
        format :json

        helpers do
          params :shared do
            optional :ref, type: Integer
            optional :note, type: String
          end
        end

        version 'v1' do
          params { use :shared }
          get('/item') { { ref: params[:ref], note: params[:note] } }
        end

        version 'v2' do
          params { use :shared, override: { ref: { type: String } } }
          get('/item') { { ref: params[:ref], note: params[:note] } }
        end
      end
    end

    it 'replaces only the fields named in the map' do
      get '/v1/item?ref=007&note=legacy'
      expect(JSON.parse(last_response.body)).to eq('ref' => 7, 'note' => 'legacy')

      get '/v2/item?ref=007&note=current'
      expect(JSON.parse(last_response.body)).to eq('ref' => '007', 'note' => 'current')
    end
  end

  it 'raises a definition-time conflict for two overrides of one parameter in one version' do
    expect do
      Class.new(Grape::API) do
        params do
          optional :ref, type: String, override: true
          optional :ref, type: Integer, override: true
        end
      end
    end.to raise_error(ArgumentError, /conflicting parameter override.*ref/)
  end

  it 'keeps duplicate declarations working when neither one overrides' do
    expect do
      Class.new(Grape::API) do
        params do
          optional :ref, type: Integer
          optional :ref, type: String
        end
      end
    end.not_to raise_error
  end
end
