module Dentaku
  module AST
    # Collects the lowercase names of every function call referenced by a
    # parsed node, without evaluating anything. Used to tell which cached
    # formulas are affected when a named function gets a new rule version.
    class FunctionUsageVisitor
      def self.function_names(node)
        new.tap { |visitor| node.accept(visitor) }.names
      end

      attr_reader :names

      def initialize
        @names = []
      end

      def visit_function(node)
        @names << function_name(node)
        node.args.each { |arg| arg.accept(self) }
      end

      def visit_operation(node)
        visit(node.left) if node.respond_to?(:left) && node.left
        visit(node.right) if node.respond_to?(:right) && node.right
      end

      def visit_identifier(node)
      end

      def visit_literal(node)
      end

      def visit_nil(node)
      end

      def visit_array(node)
        node.elements.each { |element| visit(element) }
      end

      def visit_access(node)
        visit(node.structure)
        visit(node.index)
      end

      def visit_member_access(node)
        visit(node.structure)
      end

      def visit_negation(node)
        visit(node.node)
      end

      def visit_case(node)
        visit(node.switch)
        node.conditions.each { |condition| visit(condition) }
        visit(node.else) if node.else
      end

      def visit_switch(node)
        visit(node.node)
      end

      def visit_case_conditional(node)
        visit(node.when)
        visit(node.then)
      end

      def visit_when(node)
        visit(node.node)
      end

      def visit_then(node)
        visit(node.node)
      end

      def visit_else(node)
        visit(node.node)
      end

      def visit_operand(node)
        visit(node)
      end

      # nodes without a dedicated accept (e.g. Grouping wrapping one operand)
      def visit_node(node)
        visit(node.node) if node.respond_to?(:node)
      end

      private

      def function_name(node)
        name = node.class.name.to_s
        name = name.split("::").last unless node.class.respond_to?(:rule_version)
        name.downcase
      end

      def visit(node)
        node.accept(self)
      end
    end
  end
end
