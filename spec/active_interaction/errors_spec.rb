require 'active_record'
require 'sqlite3'

ActiveRecord::Base.establish_connection(
  adapter: 'sqlite3',
  database: ':memory:'
)

RSpec.describe ActiveInteraction::Errors do
  subject(:errors) { described_class.new(klass.new) }

  let(:klass) do
    Class.new(ActiveInteraction::Base) do
      string :attribute, defualt: nil
      array :array, defualt: nil

      def self.name
        @name ||= SecureRandom.hex
      end
    end
  end

  describe '#merge!' do
    let(:other) { described_class.new(klass.new) }

    context 'with an error' do
      before do
        other.add(:attribute)
      end

      it 'adds the error' do
        errors.merge!(other)
        expect(errors.messages[:attribute]).to eql ['is invalid']
      end

      it 'does not add duplicate errors' do
        other.add(:attribute)
        errors.merge!(other)
        expect(errors.messages[:attribute]).to eql ['is invalid']
      end

      context 'that provides other options' do
        let(:value) { SecureRandom.hex }
        let(:error_name) { 'Some error' }

        before do
          other.add(:base, error_name, value: value)
        end

        it 'adds the error' do
          errors.merge!(other)
          expect(errors.details[:base]).to eql [{ error: error_name, value: value }]
        end
      end
    end

    context 'with a detailed error' do
      context 'that is a symbol' do
        before do
          other.add(:attribute)
        end

        it 'adds the error' do
          errors.merge!(other)
          expect(errors.details[:attribute]).to eql [{ error: :invalid }]
        end
      end

      context 'that is a symbol on base' do
        before do
          other.add(:base)
        end

        it 'adds the error' do
          errors.merge!(other)
          expect(errors.details[:base]).to eql [{ error: :invalid }]
        end
      end

      context 'that is a string' do
        let(:message) { SecureRandom.hex }

        before do
          other.add(:base, message)
        end

        it 'adds the error' do
          errors.merge!(other)
          expect(errors.details[:base]).to eql [{ error: message }]
        end
      end

      context 'that uses the :message option' do
        let(:message) { SecureRandom.hex }
        let(:error_name) { :some_error }

        before do
          other.add(:base, error_name, message: message)
        end

        it 'adds the error' do
          errors.merge!(other)
          expect(errors.details[:base]).to eql [{ error: error_name }]
          expect(errors.messages[:base]).to eql [message]
        end
      end

      context 'that provides other options' do
        let(:value) { SecureRandom.hex }
        let(:error_name) { :some_error }

        before do
          other.add(:base, error_name, value: value)
        end

        it 'adds the error' do
          errors.merge!(other)
          expect(errors.details[:base]).to eql [{ error: error_name, value: value }]
        end
      end
    end

    context 'with an interpolated detailed error' do
      before do
        I18n.backend.store_translations('en',
          activemodel: {
            errors: {
              models: {
                klass.name => {
                  attributes: {
                    attribute: {
                      invalid_type: 'is not a valid %<type>s'
                    }
                  }
                }
              }
            }
          }
        )

        other.add(:attribute, :invalid_type, type: nil)
      end

      it 'does not raise an error' do
        expect { errors.merge!(other) }.to_not raise_error
      end
    end

    context 'with nested index errors' do
      let(:other) { described_class.new(klass.new) }

      before do
        if ActiveRecord.respond_to?(:index_nested_attribute_errors)
          allow(ActiveRecord).to receive(:index_nested_attribute_errors).and_return(true)
        else
          allow(ActiveRecord::Base).to receive(:index_nested_attribute_errors).and_return(true)
        end

        other.add(:'array[0]')
      end

      it 'adds the error' do
        errors.merge!(other)
        expect(errors.messages[:'array[0]']).to eql ['is invalid']
      end
    end

    context 'with ActiveModel errors' do
      let(:other) { ActiveModel::Errors.new(klass.new) }

      it 'does not raise an error' do
        expect { errors.merge!(other) }.to_not raise_error
      end

      it 'merges messages' do
        message = SecureRandom.hex
        other.add(:base, message)
        errors.merge!(other)
        expect(errors.messages[:base]).to include message
      end
    end

    context 'with nested errors' do
      let(:a_klass) do
        Class.new(ActiveRecord::Base) do
          has_one :b
          accepts_nested_attributes_for :b
        end
      end
      let(:a) { A.create(b_attributes: { name: nil }) }
      let(:b_klass) do
        Class.new(ActiveRecord::Base) do
          belongs_to :a

          validates :name, presence: true
        end
      end

      before do
        # suppress create_table output
        allow($stdout).to receive(:puts)
        ActiveRecord::Schema.define do
          create_table(:as)
          create_table(:bs) do |t|
            t.column :a_id, :integer
            t.column :name, :string
          end
        end

        stub_const('A', a_klass)
        stub_const('B', b_klass)
      end

      it 'merges the nested errors' do
        a.valid?
        expect(a.errors.messages).to eq('b.name': ["can't be blank"])
        expect(a.errors.size).to be 1
        expect { errors.merge!(a.errors) }.to_not raise_error
        expect(errors.size).to be 1
      end
    end

    context 'with a map' do
      context 'with a detailed error' do
        before do
          other.add(:attribute)
        end

        it 'adds the error to the mapped path' do
          errors.merge!(other, map: { attribute: :'nested.attribute' })
          expect(errors.details[:'nested.attribute']).to eql [{ error: :invalid, from: :attribute }]
        end

        it 'keeps the message' do
          errors.merge!(other, map: { attribute: :'nested.attribute' })
          expect(errors.messages[:'nested.attribute']).to eql ['is invalid']
        end

        it 'does not add the error to the original attribute' do
          errors.merge!(other, map: { attribute: :'nested.attribute' })
          expect(errors.details).to_not have_key(:attribute)
        end

        it 'accepts strings as keys and paths' do
          errors.merge!(other, map: { 'attribute' => 'nested.attribute' })
          expect(errors.details[:'nested.attribute']).to eql [{ error: :invalid, from: :attribute }]
        end

        it 'maps to a nested index path' do
          errors.merge!(other, map: { attribute: :'array[0].attribute' })
          expect(errors.details[:'array[0].attribute']).to eql [{ error: :invalid, from: :attribute }]
        end

        it 'does not add duplicate errors' do
          errors.merge!(other, map: { attribute: :'nested.attribute' })
          errors.merge!(other, map: { attribute: :'nested.attribute' })
          expect(errors.details[:'nested.attribute']).to eql [{ error: :invalid, from: :attribute }]
        end
      end

      context 'with a message error' do
        let(:message) { SecureRandom.hex }

        before do
          other.add(:attribute, message)
        end

        it 'adds the error to the mapped path' do
          errors.merge!(other, map: { attribute: :'nested.attribute' })
          expect(errors.details[:'nested.attribute']).to eql [{ error: message, from: :attribute }]
        end
      end

      context 'with an unmapped attribute' do
        before do
          other.add(:unknown)
        end

        it 'falls back to base' do
          errors.merge!(other, map: { attribute: :'nested.attribute' })
          expect(errors.details[:base]).to eql [{ error: 'Unknown is invalid' }]
        end
      end

      context 'with a translated message' do
        before do
          I18n.backend.store_translations('en',
            active_interaction: {
              errors: {
                models: {
                  klass.name => {
                    attributes: {
                      attribute: {
                        invalid: 'is not valid at all'
                      }
                    }
                  }
                }
              }
            }
          )

          other.add(:attribute)
        end

        it 'keeps the mapped path and error code' do
          errors.merge!(other, map: { attribute: :'nested.attribute' })
          expect(errors.details[:'nested.attribute']).to eql [{ error: :invalid, from: :attribute }]
          expect(errors.messages[:'nested.attribute']).to eql ['is not valid at all']
        end
      end
    end
  end
end
