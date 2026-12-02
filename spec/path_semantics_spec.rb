require 'spec_helper'
require 'dentaku'
require 'dentaku/path'
require 'dentaku/exceptions'

RSpec.describe 'batch path semantics' do
  let(:calculator) { Dentaku::Calculator.new }

  describe 'the critical mixed-source report' do
    it 'returns both the literal dotted column and the nested path, in either order' do
      input_a = { 'region.rate' => '2', 'region' => { 'rate' => '5' } }
      input_b = { 'region' => { 'rate' => '5' }, 'region.rate' => '2' }
      expected = { 'region.rate' => 2, 'region' => { 'rate' => 5 } }

      expect(calculator.solve(input_a)).to eq(expected)
      expect(calculator.solve(input_b)).to eq(expected)
      expect(calculator.solve!(input_a)).to eq(expected)
    end

    it 'keeps the historical dotted expansion when the key is unambiguous' do
      expect(calculator.solve('region.rate' => '5'))
        .to eq('region' => { 'rate' => 5 })
    end

    it 'lets a dotted formula reference bind to the segmented source' do
      result = calculator.solve(
        'region.rate' => '2',
        'region' => { 'rate' => '5' },
        'total' => 'region.rate * 2'
      )
      expect(result).to eq(
        'region.rate' => 2,
        'region' => { 'rate' => 5 },
        'total' => 10
      )
    end
  end

  describe 'declared paths' do
    it 'keeps formula names and export paths in one batch declaration' do
      result = calculator.solve!(
        {
          flat_rate: '2',
          nested_rate: '5',
          flat_total: 'flat_rate * 2',
          nested_total: 'nested_rate * 2'
        },
        paths: {
          flat_rate: Dentaku::Path.literal('region.rate'),
          nested_rate: Dentaku::Path.segments('region', 'rate'),
          flat_total: Dentaku::Path.literal('totals.flat'),
          nested_total: Dentaku::Path.segments('totals', 'nested')
        }
      )

      expect(result).to eq(
        'region.rate' => 2,
        'region' => { 'rate' => 5 },
        'totals.flat' => 4,
        'totals' => { 'nested' => 10 }
      )
    end

    it 'accepts plain arrays and dotted strings as path specs' do
      result = calculator.solve!(
        { rate: '2' },
        paths: { rate: ['rows', 0, 'rate'] }
      )
      expect(result).to eq('rows' => [{ 'rate' => 2 }])

      result = calculator.solve!(
        { rate: '2' },
        paths: { rate: 'rows.rate' }
      )
      expect(result).to eq('rows' => { 'rate' => 2 })
    end

    it 'treats an integer segment as an array index and a numeric string as a hash key' do
      result = calculator.solve!(
        { rate: '2', total: 'rate * 3' },
        paths: { rate: ['rows', 0, 'rate'], total: ['rows', 0, 'total'] }
      )
      expect(result).to eq('rows' => [{ 'rate' => 2, 'total' => 6 }])

      result = calculator.solve!(
        { rate: '2' },
        paths: { rate: ['rows', '0', 'rate'] }
      )
      expect(result).to eq('rows' => { '0' => { 'rate' => 2 } })
    end
  end

  describe 'path modes and saved-config markers' do
    it 'treats undeclared dotted keys as literal in explicit mode' do
      expect(
        calculator.solve(
          { 'region.rate' => '2', 'region' => { 'rate' => '5' } },
          path_mode: :explicit
        )
      ).to eq('region.rate' => 2, 'region' => { 'rate' => 5 })
    end

    it 'accepts a literal-key marker without a full path declaration' do
      expect(calculator.solve({ 'region.rate' => '5' }, literal: ['region.rate']))
        .to eq('region.rate' => 5)
    end

    it 'retains the old order-dependent result in legacy mode' do
      expect(
        calculator.solve(
          { 'region.rate' => '2', 'region' => { 'rate' => '5' } },
          path_mode: :legacy
        )
      ).to eq('region' => { 'rate' => 5 })

      expect(
        calculator.solve(
          { 'region' => { 'rate' => '5' }, 'region.rate' => '2' },
          path_mode: :legacy
        )
      ).to eq('region' => { 'rate' => 2 })
    end

    it 'keeps working with ordinary symbol-keyed batches' do
      result = calculator.solve!(a: '1', b: 'a + 2', c: 'b * 3')
      expect(result).to eq(a: 1, b: 3, c: 9)
    end
  end

  describe 'conflict diagnostics' do
    it 'reports both original locations when two entries target the same node' do
      expect {
        calculator.solve!(
          { nested: { rate: '2' }, duplicate: '5' },
          paths: { duplicate: ['nested', 'rate'] }
        )
      }.to raise_error(Dentaku::PathConflictError) { |error|
        expect(error.locations.length).to eq(2)
        expect(error.message).to include('$.nested.rate')
        expect(error.path.location).to eq('$.nested.rate')
      }
    end

    it 'reports a value/container overlap at the shorter path' do
      expect {
        calculator.solve!(
          { area: '3', detail: '4' },
          paths: { area: ['report'], detail: ['report', 'nested'] }
        )
      }.to raise_error(Dentaku::PathConflictError, /path conflict at \$\.report/)
    end

    it 'locates conflicts at deeper nesting levels with the original spellings' do
      expect {
        calculator.solve!(
          {
            source_a: '1',
            source_b: '2'
          },
          paths: {
            source_a: Dentaku::Path.segments('dept', 'team', 'rate'),
            source_b: Dentaku::Path.segments('dept', 'team', 'rate')
          }
        )
      }.to raise_error(Dentaku::PathConflictError) { |error|
        expect(error.message).to include('$.dept.team.rate')
        expect(error.locations.length).to eq(2)
      }
    end

    it 'surfaces path coordinates for dotted literal segments' do
      error = begin
        calculator.solve!(
          { a: '1', b: '2' },
          paths: {
            a: Dentaku::Path.literal('region.rate'),
            b: Dentaku::Path.literal('region.rate')
          }
        )
        nil
      rescue Dentaku::PathConflictError => e
        e
      end
      expect(error).not_to be_nil
      expect(error.message).to include("$['region.rate']")
    end
  end

  describe 'permissive solving' do
    it 'still returns :undefined for formula errors while preserving path outputs' do
      result = calculator.solve(
        { good: '2', bad: 'missing_field + 1' },
        paths: { good: Dentaku::Path.literal('report.good') }
      )
      expect(result).to eq('report.good' => 2, bad: :undefined)
    end
  end

  describe Dentaku::Path do
    it 'renders coordinates and equality' do
      expect(Dentaku::Path.literal('region.rate').location).to eq("$['region.rate']")
      expect(Dentaku::Path.segments('rows', 0, 'rate').location).to eq('$.rows[0].rate')
      expect(Dentaku::Path.segments('a', 'b')).to eq(Dentaku::Path.parse('a.b'))
      expect(Dentaku::Path.parse(['rows', 0, 'rate']).segments).to eq(['rows', 0, 'rate'])
    end
  end
end
