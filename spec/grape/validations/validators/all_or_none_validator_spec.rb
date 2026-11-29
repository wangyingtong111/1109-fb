# frozen_string_literal: true

describe Grape::Validations::Validators::AllOrNoneOfValidator do
  describe '#validate!' do
    subject(:validate) { post path, params }

    describe '/' do
      let(:app) do
        Class.new(Grape::API) do
          rescue_from Grape::Exceptions::ValidationErrors do |e|
            error!(e.errors.transform_keys! { |key| key.join(',') }, 400)
          end

          params do
            optional :beer, :wine, type: Grape::API::Boolean
            all_or_none_of :beer, :wine
          end
          post do
          end
        end
      end

      context 'when all restricted params are present' do
        let(:path) { '/' }
        let(:params) { { beer: true, wine: true } }

        it 'does not return a validation error' do
          validate
          expect(last_response.status).to eq 201
        end
      end

      context 'when a subset of restricted params are present' do
        let(:path) { '/' }
        let(:params) { { beer: true } }

        it 'returns a validation error' do
          validate
          expect(last_response.status).to eq 400
          expect(JSON.parse(last_response.body)).to eq(
            'beer,wine' => ['provide all or none of parameters']
          )
        end
      end

      context 'when no restricted params are present' do
        let(:path) { '/' }
        let(:params) { { somethingelse: true } }

        it 'does not return a validation error' do
          validate
          expect(last_response.status).to eq 201
        end
      end
    end

    describe '/mixed-params' do
      let(:app) do
        Class.new(Grape::API) do
          rescue_from Grape::Exceptions::ValidationErrors do |e|
            error!(e.errors.transform_keys! { |key| key.join(',') }, 400)
          end

          params do
            optional :beer, :wine, :other, type: Grape::API::Boolean
            all_or_none_of :beer, :wine
          end
          post 'mixed-params' do
          end
        end
      end

      let(:path) { '/mixed-params' }
      let(:params) { { beer: true, wine: true, other: true } }

      it 'does not return a validation error' do
        validate
        expect(last_response.status).to eq 201
      end
    end

    describe '/custom-message' do
      let(:app) do
        Class.new(Grape::API) do
          rescue_from Grape::Exceptions::ValidationErrors do |e|
            error!(e.errors.transform_keys! { |key| key.join(',') }, 400)
          end

          params do
            optional :beer, :wine, type: Grape::API::Boolean
            all_or_none_of :beer, :wine, message: 'choose all or none'
          end
          post '/custom-message' do
          end
        end
      end

      let(:path) { '/custom-message' }
      let(:params) { { beer: true } }

      it 'returns a validation error' do
        validate
        expect(last_response.status).to eq 400
        expect(JSON.parse(last_response.body)).to eq(
          'beer,wine' => ['choose all or none']
        )
      end
    end

    describe '/nested-hash' do
      let(:app) do
        Class.new(Grape::API) do
          rescue_from Grape::Exceptions::ValidationErrors do |e|
            error!(e.errors.transform_keys! { |key| key.join(',') }, 400)
          end

          params do
            requires :item, type: Hash do
              optional :beer, :wine, type: Grape::API::Boolean
              all_or_none_of :beer, :wine
            end
          end
          post '/nested-hash' do
          end
        end
      end

      let(:path) { '/nested-hash' }
      let(:params) { { item: { beer: true } } }

      it 'returns a validation error with full names of the params' do
        validate
        expect(last_response.status).to eq 400
        expect(JSON.parse(last_response.body)).to eq(
          'item[beer],item[wine]' => ['provide all or none of parameters']
        )
      end
    end

    describe '/nested-array' do
      let(:app) do
        Class.new(Grape::API) do
          rescue_from Grape::Exceptions::ValidationErrors do |e|
            error!(e.errors.transform_keys! { |key| key.join(',') }, 400)
          end

          params do
            requires :items, type: Array do
              optional :beer, :wine, type: Grape::API::Boolean
              all_or_none_of :beer, :wine
            end
          end
          post '/nested-array' do
          end
        end
      end

      let(:path) { '/nested-array' }
      let(:params) { { items: [{ beer: true, wine: true }, { wine: true }] } }

      it 'returns a validation error with full names of the params' do
        validate
        expect(last_response.status).to eq 400
        expect(JSON.parse(last_response.body)).to eq(
          'items[1][beer],items[1][wine]' => ['provide all or none of parameters']
        )
      end
    end

    describe '/deeply-nested-array' do
      let(:app) do
        Class.new(Grape::API) do
          rescue_from Grape::Exceptions::ValidationErrors do |e|
            error!(e.errors.transform_keys! { |key| key.join(',') }, 400)
          end

          params do
            requires :items, type: Array do
              requires :nested_items, type: Array do
                optional :beer, :wine, type: Grape::API::Boolean
                all_or_none_of :beer, :wine
              end
            end
          end
          post '/deeply-nested-array' do
          end
        end
      end

      let(:path) { '/deeply-nested-array' }
      let(:params) { { items: [{ nested_items: [{ beer: true }] }] } }

      it 'returns a validation error with full names of the params' do
        validate
        expect(last_response.status).to eq 400
        expect(JSON.parse(last_response.body)).to eq(
          'items[0][nested_items][0][beer],items[0][nested_items][0][wine]' => [
            'provide all or none of parameters'
          ]
        )
      end
    end

    describe 'when the same attr is named twice in the group' do
      let(:app) do
        Class.new(Grape::API) do
          rescue_from Grape::Exceptions::ValidationErrors do |e|
            error!(e.errors.transform_keys! { |key| key.join(',') }, 400)
          end

          params do
            optional :beer
            optional :wine
            all_or_none_of(*%i[beer beer wine])
          end
          post do
          end
        end
      end

      let(:path) { '/' }

      context 'when every unique attr is sent' do
        let(:params) { { beer: true, wine: true } }

        it 'does not return a validation error' do
          validate
          expect(last_response.status).to eq 201
        end
      end

      context 'when only some unique attrs are sent' do
        let(:params) { { beer: true } }

        it 'returns a validation error with deduplicated names' do
          validate
          expect(last_response.status).to eq 400
          expect(JSON.parse(last_response.body)).to eq(
            'beer,wine' => ['provide all or none of parameters']
          )
        end
      end
    end

    describe 'when reading request input' do
      let(:app) do
        Class.new(Grape::API) do
          format :json

          rescue_from Grape::Exceptions::ValidationErrors do |e|
            error!(e.errors.transform_keys! { |key| key.join(',') }, 400)
          end

          params do
            optional :notes
            optional :start, type: Date, default: -> { Date.new(2026, 1, 1) }
            optional :finish, type: Date
            all_or_none_of :start, :finish, source: true
          end
          post '/request-input' do
            { start: params[:start], finish: params[:finish], notes: params[:notes] }
          end
        end
      end

      let(:path) { '/request-input' }

      context 'when the request sends neither range endpoint' do
        let(:params) { { notes: 'updated' } }

        it 'skips the group and keeps the default readable' do
          validate

          expect(last_response.status).to eq 201
          expect(JSON.parse(last_response.body)).to eq(
            'start' => '2026-01-01',
            'finish' => nil,
            'notes' => 'updated'
          )
        end
      end

      context 'when the request sends only start' do
        let(:params) { { start: '2026-02-01', notes: 'updated' } }

        it 'reports the incomplete group' do
          validate

          expect(last_response.status).to eq 400
          expect(JSON.parse(last_response.body)).to eq(
            'start,finish' => ['provide all or none of parameters']
          )
        end
      end

      context 'when the request sends both range endpoints' do
        let(:params) { { start: '2026-02-01', finish: '2026-03-01', notes: 'updated' } }

        it 'passes the group and keeps the submitted values' do
          validate

          expect(last_response.status).to eq 201
          expect(JSON.parse(last_response.body)).to eq(
            'start' => '2026-02-01',
            'finish' => '2026-03-01',
            'notes' => 'updated'
          )
        end
      end
    end

    describe 'when not reading request input' do
      let(:app) do
        Class.new(Grape::API) do
          rescue_from Grape::Exceptions::ValidationErrors do |e|
            error!(e.errors.transform_keys! { |key| key.join(',') }, 400)
          end

          params do
            optional :start, type: Integer, default: 4
            optional :finish, type: Integer
            all_or_none_of :start, :finish
          end
          post '/default-input' do
          end
        end
      end

      let(:path) { '/default-input' }
      let(:params) { {} }

      it 'keeps judging a service-side default as present' do
        validate

        expect(last_response.status).to eq 400
        expect(JSON.parse(last_response.body)).to eq(
          'start,finish' => ['provide all or none of parameters']
        )
      end
    end
  end
end
