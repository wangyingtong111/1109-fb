# Natural Language Toolkit: Probabilistic Chart Parsers
#
# Copyright (C) 2001-2026 NLTK Project
# Author: Edward Loper <edloper@gmail.com>
#         Steven Bird <stevenbird1@gmail.com>
# URL: <https://www.nltk.org/>
# For license information, see LICENSE.TXT

"""
Classes and interfaces for associating probabilities with tree
structures that represent the internal organization of a text.  The
probabilistic parser module defines ``BottomUpProbabilisticChartParser``.

``BottomUpProbabilisticChartParser`` is an abstract class that implements
a bottom-up chart parser for ``PCFG`` grammars.  It maintains a queue of edges,
and adds them to the chart one at a time.  The ordering of this queue
is based on the probabilities associated with the edges, allowing the
parser to expand more likely edges before less likely ones.  Each
subclass implements a different queue ordering, producing different
search strategies.  Currently the following subclasses are defined:

  - ``InsideChartParser`` searches edges in decreasing order of
    their trees' inside probabilities.
  - ``RandomChartParser`` searches edges in random order.
  - ``LongestChartParser`` searches edges in decreasing order of their
    location's length.

The ``BottomUpProbabilisticChartParser`` constructor has an optional
argument beam_size.  If non-zero, this controls the size of the beam
(aka the edge queue).  This option is most useful with InsideChartParser.
"""

##//////////////////////////////////////////////////////
##  Bottom-Up PCFG Chart Parser
##//////////////////////////////////////////////////////

# [XX] This might not be implemented quite right -- it would be better
# to associate probabilities with child pointer lists.

import heapq
import random
from functools import reduce

from nltk.grammar import PCFG, Nonterminal
from nltk.parse.api import ParserI
from nltk.parse.chart import AbstractChartRule, Chart, LeafEdge, TreeEdge
from nltk.termsec import safe_print
from nltk.tree import ProbabilisticTree, Tree


# Probabilistic edges
class ProbabilisticLeafEdge(LeafEdge):
    def prob(self):
        return 1.0


class ProbabilisticTreeEdge(TreeEdge):
    def __init__(self, prob, *args, **kwargs):
        TreeEdge.__init__(self, *args, **kwargs)
        self._prob = prob
        # two edges with different probabilities are not equal.
        self._comparison_key = (self._comparison_key, prob)

    def prob(self):
        return self._prob

    @staticmethod
    def from_production(production, index, p):
        return ProbabilisticTreeEdge(
            p, (index, index), production.lhs(), production.rhs(), 0
        )


# Rules using probabilistic edges
class ProbabilisticBottomUpInitRule(AbstractChartRule):
    NUM_EDGES = 0

    def apply(self, chart, grammar):
        for index in range(chart.num_leaves()):
            new_edge = ProbabilisticLeafEdge(chart.leaf(index), index)
            if chart.insert(new_edge, ()):
                yield new_edge


class ProbabilisticBottomUpPredictRule(AbstractChartRule):
    NUM_EDGES = 1

    def apply(self, chart, grammar, edge):
        if edge.is_incomplete():
            return
        for prod in grammar.productions():
            if edge.lhs() == prod.rhs()[0]:
                new_edge = ProbabilisticTreeEdge.from_production(
                    prod, edge.start(), prod.prob()
                )
                if chart.insert(new_edge, ()):
                    yield new_edge


class ProbabilisticFundamentalRule(AbstractChartRule):
    NUM_EDGES = 2

    def apply(self, chart, grammar, left_edge, right_edge):
        # Make sure the rule is applicable.
        if not (
            left_edge.end() == right_edge.start()
            and left_edge.nextsym() == right_edge.lhs()
            and left_edge.is_incomplete()
            and right_edge.is_complete()
        ):
            return

        # Construct the new edge.
        p = left_edge.prob() * right_edge.prob()
        new_edge = ProbabilisticTreeEdge(
            p,
            span=(left_edge.start(), right_edge.end()),
            lhs=left_edge.lhs(),
            rhs=left_edge.rhs(),
            dot=left_edge.dot() + 1,
        )

        # Add it to the chart, with appropriate child pointers.
        changed_chart = False
        for cpl1 in chart.child_pointer_lists(left_edge):
            if chart.insert(new_edge, cpl1 + (right_edge,)):
                changed_chart = True

        # If we changed the chart, then generate the edge.
        if changed_chart:
            yield new_edge


class SingleEdgeProbabilisticFundamentalRule(AbstractChartRule):
    NUM_EDGES = 1

    _fundamental_rule = ProbabilisticFundamentalRule()

    def apply(self, chart, grammar, edge1):
        fr = self._fundamental_rule
        if edge1.is_incomplete():
            # edge1 = left_edge; edge2 = right_edge
            for edge2 in chart.select(
                start=edge1.end(), is_complete=True, lhs=edge1.nextsym()
            ):
                yield from fr.apply(chart, grammar, edge1, edge2)
        else:
            # edge2 = left_edge; edge1 = right_edge
            for edge2 in chart.select(
                end=edge1.start(), is_complete=False, nextsym=edge1.lhs()
            ):
                yield from fr.apply(chart, grammar, edge2, edge1)

    def __str__(self):
        return "Fundamental Rule"


class BottomUpProbabilisticChartParser(ParserI):
    """
    An abstract bottom-up parser for ``PCFG`` grammars that uses a ``Chart`` to
    record partial results.  ``BottomUpProbabilisticChartParser`` maintains
    a queue of edges that can be added to the chart.  This queue is
    initialized with edges for each token in the text that is being
    parsed.  ``BottomUpProbabilisticChartParser`` inserts these edges into
    the chart one at a time, starting with the most likely edges, and
    proceeding to less likely edges.  For each edge that is added to
    the chart, it may become possible to insert additional edges into
    the chart; these are added to the queue.  This process continues
    until enough complete parses have been generated, or until the
    queue is empty.

    The sorting order for the queue is not specified by
    ``BottomUpProbabilisticChartParser``.  Different sorting orders will
    result in different search strategies.  The sorting order for the
    queue is defined by the method ``sort_queue``; subclasses are required
    to provide a definition for this method.

    :type _grammar: PCFG
    :ivar _grammar: The grammar used to parse sentences.
    :type _trace: int
    :ivar _trace: The level of tracing output that should be generated
        when parsing a text.
    """

    def __init__(self, grammar, beam_size=0, trace=0):
        """
        Create a new ``BottomUpProbabilisticChartParser``, that uses
        ``grammar`` to parse texts.

        :type grammar: PCFG
        :param grammar: The grammar used to parse texts.
        :type beam_size: int
        :param beam_size: The maximum length for the parser's edge queue.
        :type trace: int
        :param trace: The level of tracing that should be used when
            parsing a text.  ``0`` will generate no tracing output;
            and higher numbers will produce more verbose tracing
            output.
        """
        if not isinstance(grammar, PCFG):
            raise ValueError("The grammar must be probabilistic PCFG")
        self._grammar = grammar
        self.beam_size = beam_size
        self._trace = trace

    def grammar(self):
        return self._grammar

    def trace(self, trace=2):
        """
        Set the level of tracing output that should be generated when
        parsing a text.

        :type trace: int
        :param trace: The trace level.  A trace level of ``0`` will
            generate no tracing output; and higher trace levels will
            produce more verbose tracing output.
        :rtype: None
        """
        self._trace = trace

    def _build_chart(self, tokens, beam_size=None):
        self._grammar.check_coverage(tokens)
        chart = Chart(list(tokens))
        grammar = self._grammar

        if beam_size is None:
            beam_size = self.beam_size

        # Chart parser rules.
        bu_init = ProbabilisticBottomUpInitRule()
        bu = ProbabilisticBottomUpPredictRule()
        fr = SingleEdgeProbabilisticFundamentalRule()

        # Our queue
        queue = []

        # Initialize the chart.
        for edge in bu_init.apply(chart, grammar):
            if self._trace > 1:
                safe_print(
                    "  %-50s [%s]"
                    % (chart.pretty_format_edge(edge, width=2), edge.prob())
                )
            queue.append(edge)

        while len(queue) > 0:
            # Re-sort the queue.
            self.sort_queue(queue, chart)

            # Prune the queue to the correct size if a beam was defined
            if beam_size:
                self._prune(queue, chart)

            # Get the best edge.
            edge = queue.pop()
            if self._trace > 0:
                safe_print(
                    "  %-50s [%s]"
                    % (chart.pretty_format_edge(edge, width=2), edge.prob())
                )

            # Apply BU & FR to it.
            queue.extend(bu.apply(chart, grammar, edge))
            queue.extend(fr.apply(chart, grammar, edge))

        return chart

    # TODO: change this to conform more with the standard ChartParser
    def parse(self, tokens):
        grammar = self._grammar
        chart = self._build_chart(tokens)

        # Get a list of complete parses.
        parses = list(chart.parses(grammar.start(), ProbabilisticTree))

        # Assign probabilities to the trees.
        prod_probs = {}
        for prod in grammar.productions():
            prod_probs[prod.lhs(), prod.rhs()] = prod.prob()
        for parse in parses:
            self._setprob(parse, prod_probs)

        # Sort by probability
        parses.sort(reverse=True, key=lambda tree: tree.prob())

        return iter(parses)

    def _setprob(self, tree, prod_probs):
        if tree.prob() is not None:
            return

        # Get the prob of the CFG production.
        lhs = Nonterminal(tree.label())
        rhs = []
        for child in tree:
            if isinstance(child, Tree):
                rhs.append(Nonterminal(child.label()))
            else:
                rhs.append(child)
        prob = prod_probs[lhs, tuple(rhs)]

        # Get the probs of children.
        for child in tree:
            if isinstance(child, Tree):
                self._setprob(child, prod_probs)
                prob *= child.prob()

        tree.set_prob(prob)

    def sort_queue(self, queue, chart):
        """
        Sort the given queue of ``Edge`` objects, placing the edge that should
        be tried first at the beginning of the queue.  This method
        will be called after each ``Edge`` is added to the queue.

        :param queue: The queue of ``Edge`` objects to sort.  Each edge in
            this queue is an edge that could be added to the chart by
            the fundamental rule; but that has not yet been added.
        :type queue: list(Edge)
        :param chart: The chart being used to parse the text.  This
            chart can be used to provide extra information for sorting
            the queue.
        :type chart: Chart
        :rtype: None
        """
        raise NotImplementedError()

    def _prune(self, queue, chart):
        """Discard items in the queue if the queue is longer than the beam."""
        if len(queue) > self.beam_size:
            split = len(queue) - self.beam_size
            if self._trace > 2:
                for edge in queue[:split]:
                    safe_print(
                        "  %-50s [DISCARDED]" % chart.pretty_format_edge(edge, 2)
                    )
            del queue[:split]


class _KBestCandidate:
    """A lazily materialized candidate parse (or subtree)."""

    __slots__ = ("prob", "tie_key", "fingerprint", "label", "children", "leaf")

    def __init__(
        self, prob, tie_key, fingerprint, label=None, children=None, leaf=None
    ):
        self.prob = prob
        self.tie_key = tie_key
        self.fingerprint = fingerprint
        self.label = label
        self.children = children
        self.leaf = leaf

    def materialize(self, memo=None):
        if self.children is None:
            return self.leaf
        if memo is None:
            memo = {}
        key = id(self)
        if key in memo:
            return memo[key]
        children = [child.materialize(memo) for child in self.children]
        tree = ProbabilisticTree(self.label, children)
        tree.set_prob(self.prob)
        memo[key] = tree
        return tree


class _KBestForest:
    """Extract the best unique parses from a completed chart.

    The chart is a packed forest, so a k-best list can be computed for each
    edge without expanding the exponentially many trees in the forest.  Only
    the final selected candidates are converted into ``ProbabilisticTree``
    objects.
    """

    def __init__(self, chart, grammar, k):
        self.chart = chart
        self.k = k
        self.prod_order = {}
        self.prod_probs = {}
        for index, production in enumerate(grammar.productions()):
            key = (production.lhs(), tuple(production.rhs()))
            self.prod_order.setdefault(key, index)
            self.prod_probs[key] = production.prob()
        self._memo = {}
        self._active = set()

    def candidates(self, edge):
        if edge in self._memo:
            return self._memo[edge]
        if edge in self._active:
            # Match Chart._trees: a cyclic derivation bypassing this edge
            # does not contribute any finite tree.
            return []
        if isinstance(edge, LeafEdge):
            token = self.chart.leaf(edge.start())
            result = [
                _KBestCandidate(
                    1.0, (), ("leaf", self._hashable(token)), leaf=token
                )
            ]
            self._memo[edge] = result
            return result
        if edge.is_incomplete():
            self._memo[edge] = []
            return []

        self._active.add(edge)
        try:
            streams = []
            for cpl in self.chart.child_pointer_lists(edge):
                child_lists = [self.candidates(child) for child in cpl]
                if any(not candidates for candidates in child_lists):
                    continue
                streams.append(self._combinations(edge, child_lists))
            result = self._take_top_k(streams)
        finally:
            self._active.discard(edge)

        self._memo[edge] = result
        return result

    @staticmethod
    def _hashable(value):
        try:
            hash(value)
        except TypeError:
            return repr(value)
        return value

    def _combinations(self, edge, child_lists):
        production_key = (edge.lhs(), tuple(edge.rhs()))
        production_index = self.prod_order.get(production_key, len(self.prod_order))
        production_prob = self.prod_probs.get(production_key, edge.prob())

        if not child_lists:
            yield (
                self._combination_key(
                    production_index, production_prob, child_lists, ()
                ),
                edge,
                production_index,
                production_prob,
                (),
                (),
            )
            return

        start = (0,) * len(child_lists)
        heap = [
            (
                self._combination_key(
                    production_index, production_prob, child_lists, start
                ),
                start,
            )
        ]
        visited = {start}
        while heap:
            key, indices = heapq.heappop(heap)
            yield (
                key,
                edge,
                production_index,
                production_prob,
                indices,
                child_lists,
            )

            for position in range(len(child_lists)):
                if indices[position] + 1 >= len(child_lists[position]):
                    continue
                next_indices = list(indices)
                next_indices[position] += 1
                next_indices = tuple(next_indices)
                if next_indices in visited:
                    continue
                visited.add(next_indices)
                heapq.heappush(
                    heap,
                    (
                        self._combination_key(
                            production_index,
                            production_prob,
                            child_lists,
                            next_indices,
                        ),
                        next_indices,
                    ),
                )

    @staticmethod
    def _combination_key(production_index, production_prob, child_lists, indices):
        prob = production_prob
        tie_key = [production_index]
        for position, child_list in enumerate(child_lists):
            child = child_list[indices[position]]
            prob *= child.prob
            tie_key.append(child.tie_key)
        return (-prob, tuple(tie_key))

    def _make_candidate(
        self, edge, production_index, production_prob, indices=(), child_lists=()
    ):
        children = tuple(
            child_list[indices[position]]
            for position, child_list in enumerate(child_lists)
        )
        prob = production_prob
        tie_key = [production_index]
        for child in children:
            prob *= child.prob
            tie_key.append(child.tie_key)
        label = edge.lhs().symbol()
        fingerprint = (
            "tree",
            label,
            tuple(child.fingerprint for child in children),
        )
        return _KBestCandidate(
            prob,
            tuple(tie_key),
            fingerprint,
            label=label,
            children=children,
        )

    def _take_top_k(self, streams):
        heap = []
        iterators = []
        for stream_index, stream in enumerate(streams):
            iterator = iter(stream)
            iterators.append(iterator)
            try:
                payload = next(iterator)
            except StopIteration:
                continue
            heapq.heappush(heap, (payload[0], stream_index, payload))

        result = []
        seen = set()
        while heap and len(result) < self.k:
            _, stream_index, payload = heapq.heappop(heap)
            candidate = self._make_candidate(*payload[1:])
            if candidate.fingerprint in seen:
                self._advance(heap, iterators, stream_index)
                continue
            seen.add(candidate.fingerprint)
            result.append(candidate)
            if len(result) < self.k:
                self._advance(heap, iterators, stream_index)
        return result

    @staticmethod
    def _advance(heap, iterators, stream_index):
        try:
            payload = next(iterators[stream_index])
        except StopIteration:
            return
        heapq.heappush(heap, (payload[0], stream_index, payload))


class InsideChartParser(BottomUpProbabilisticChartParser):
    """
    A bottom-up parser for ``PCFG`` grammars that tries edges in descending
    order of the inside probabilities of their trees.  The "inside
    probability" of a tree is simply the
    probability of the entire tree, ignoring its context.  In
    particular, the inside probability of a tree generated by
    production *p* with children *c[1], c[2], ..., c[n]* is
    *P(p)P(c[1])P(c[2])...P(c[n])*; and the inside
    probability of a token is 1 if it is present in the text, and 0 if
    it is absent.

    This sorting order results in a type of lowest-cost-first search
    strategy.
    """

    # Inherit constructor.
    def parse(self, tokens, k=None):
        """Parse ``tokens``.

        With no ``k``, this retains the original behaviour and returns an
        iterator over every complete parse.  With ``k``, it returns the exact
        ``k`` best parses as a list (see :meth:`parse_top_k`).
        """
        if k is not None:
            return self.parse_top_k(tokens, k)
        return super().parse(tokens)

    def parse_top_k(self, tokens, k=None, *, top_k=None):
        """Return the exact ``k`` best complete parses of ``tokens``.

        Candidate trees are ranked by descending probability.  Equally
        probable distinct trees are ordered by the declaration order of the
        productions in the grammar.  Identical trees are returned only once.

        The complete chart (the packed parse forest) is always built without
        a beam, and only the selected trees are materialized, so this is an
        exact k-best result rather than a beam-search approximation.

        :type tokens: list(str)
        :param tokens: The tokens to parse.
        :type k: int
        :param k: The number of parses to return.
        :rtype: list(ProbabilisticTree)
        """
        if top_k is not None:
            if k is not None:
                raise TypeError("specify only one of k and top_k")
            k = top_k
        if k is None:
            raise TypeError("k must be a non-negative integer")
        if isinstance(k, bool) or not isinstance(k, int):
            raise TypeError("k must be a non-negative integer")
        if k < 0:
            raise ValueError("k must be a non-negative integer")
        if k == 0:
            return []

        # This entry point is exact, so it deliberately ignores beam_size.
        chart = self._build_chart(tokens, beam_size=0)
        forest = _KBestForest(chart, self._grammar, k)
        streams = []
        for edge in chart.select(
            start=0,
            end=chart.num_leaves(),
            lhs=self._grammar.start(),
            is_complete=True,
        ):
            for cpl in chart.child_pointer_lists(edge):
                child_lists = [forest.candidates(child) for child in cpl]
                if any(not candidates for candidates in child_lists):
                    continue
                streams.append(forest._combinations(edge, child_lists))
        selected = forest._take_top_k(streams)
        memo = {}
        return [candidate.materialize(memo) for candidate in selected]

    # Common names for the same exact k-best entry point.
    def parse_topk(self, tokens, k):
        return self.parse_top_k(tokens, k)

    def parse_kbest(self, tokens, k):
        return self.parse_top_k(tokens, k)

    def top_k(self, tokens, k):
        return self.parse_top_k(tokens, k)

    def kbest(self, tokens, k):
        return self.parse_top_k(tokens, k)

    def parse_nbest(self, tokens, n):
        return self.parse_top_k(tokens, n)

    def nbest(self, tokens, n):
        return self.parse_top_k(tokens, n)

    def n_best(self, tokens, n):
        return self.parse_top_k(tokens, n)

    def sort_queue(self, queue, chart):
        """
        Sort the given queue of edges, in descending order of the
        inside probabilities of the edges' trees.

        :param queue: The queue of ``Edge`` objects to sort.  Each edge in
            this queue is an edge that could be added to the chart by
            the fundamental rule; but that has not yet been added.
        :type queue: list(Edge)
        :param chart: The chart being used to parse the text.  This
            chart can be used to provide extra information for sorting
            the queue.
        :type chart: Chart
        :rtype: None
        """
        queue.sort(key=lambda edge: edge.prob())


# Eventually, this will become some sort of inside-outside parser:
# class InsideOutsideParser(BottomUpProbabilisticChartParser):
#     def __init__(self, grammar, trace=0):
#         # Inherit docs.
#         BottomUpProbabilisticChartParser.__init__(self, grammar, trace)
#
#         # Find the best path from S to each nonterminal
#         bestp = {}
#         for production in grammar.productions(): bestp[production.lhs()]=0
#         bestp[grammar.start()] = 1.0
#
#         for i in range(len(grammar.productions())):
#             for production in grammar.productions():
#                 lhs = production.lhs()
#                 for elt in production.rhs():
#                     bestp[elt] = max(bestp[lhs]*production.prob(),
#                                      bestp.get(elt,0))
#
#         self._bestp = bestp
#         for (k,v) in self._bestp.items(): print(k,v)
#
#     def _sortkey(self, edge):
#         return edge.structure()[PROB] * self._bestp[edge.lhs()]
#
#     def sort_queue(self, queue, chart):
#         queue.sort(key=self._sortkey)


class RandomChartParser(BottomUpProbabilisticChartParser):
    """
    A bottom-up parser for ``PCFG`` grammars that tries edges in random order.
    This sorting order results in a random search strategy.
    """

    # Inherit constructor
    def sort_queue(self, queue, chart):
        i = random.randint(0, len(queue) - 1)
        (queue[-1], queue[i]) = (queue[i], queue[-1])


class UnsortedChartParser(BottomUpProbabilisticChartParser):
    """
    A bottom-up parser for ``PCFG`` grammars that tries edges in whatever order.
    """

    # Inherit constructor
    def sort_queue(self, queue, chart):
        return


class LongestChartParser(BottomUpProbabilisticChartParser):
    """
    A bottom-up parser for ``PCFG`` grammars that tries longer edges before
    shorter ones.  This sorting order results in a type of best-first
    search strategy.
    """

    # Inherit constructor
    def sort_queue(self, queue, chart):
        queue.sort(key=lambda edge: edge.length())


##//////////////////////////////////////////////////////
##  Test Code
##//////////////////////////////////////////////////////


def demo(choice=None, draw_parses=None, print_parses=None):
    """
    A demonstration of the probabilistic parsers.  The user is
    prompted to select which demo to run, and how many parses should
    be found; and then each parser is run on the same demo, and a
    summary of the results are displayed.
    """
    import sys
    import time

    from nltk import tokenize
    from nltk.parse import pchart

    # Define two demos.  Each demo has a sentence and a grammar.
    toy_pcfg1 = PCFG.fromstring(
        """
    S -> NP VP [1.0]
    NP -> Det N [0.5] | NP PP [0.25] | 'John' [0.1] | 'I' [0.15]
    Det -> 'the' [0.8] | 'my' [0.2]
    N -> 'man' [0.5] | 'telescope' [0.5]
    VP -> VP PP [0.1] | V NP [0.7] | V [0.2]
    V -> 'ate' [0.35] | 'saw' [0.65]
    PP -> P NP [1.0]
    P -> 'with' [0.61] | 'under' [0.39]
    """
    )

    toy_pcfg2 = PCFG.fromstring(
        """
    S    -> NP VP         [1.0]
    VP   -> V NP          [.59]
    VP   -> V             [.40]
    VP   -> VP PP         [.01]
    NP   -> Det N         [.41]
    NP   -> Name          [.28]
    NP   -> NP PP         [.31]
    PP   -> P NP          [1.0]
    V    -> 'saw'         [.21]
    V    -> 'ate'         [.51]
    V    -> 'ran'         [.28]
    N    -> 'boy'         [.11]
    N    -> 'cookie'      [.12]
    N    -> 'table'       [.13]
    N    -> 'telescope'   [.14]
    N    -> 'hill'        [.5]
    Name -> 'Jack'        [.52]
    Name -> 'Bob'         [.48]
    P    -> 'with'        [.61]
    P    -> 'under'       [.39]
    Det  -> 'the'         [.41]
    Det  -> 'a'           [.31]
    Det  -> 'my'          [.28]
    """
    )

    demos = [
        ("I saw John with my telescope", toy_pcfg1),
        ("the boy saw Jack with Bob under the table with a telescope", toy_pcfg2),
    ]

    if choice is None:
        # Ask the user which demo they want to use.
        safe_print()
        for i in range(len(demos)):
            safe_print(f"{i + 1:>3}: {demos[i][0]}")
            safe_print("     %r" % demos[i][1])
            safe_print()
        safe_print("Which demo (%d-%d)? " % (1, len(demos)), end=" ")
        choice = int(sys.stdin.readline().strip()) - 1
    try:
        sent, grammar = demos[choice]
    except Exception:
        safe_print("Bad sentence number")
        return

    # Tokenize the sentence.
    tokens = sent.split()

    # Define a list of parsers.  We'll use all parsers.
    parsers = [
        pchart.InsideChartParser(grammar),
        pchart.RandomChartParser(grammar),
        pchart.UnsortedChartParser(grammar),
        pchart.LongestChartParser(grammar),
        pchart.InsideChartParser(grammar, beam_size=len(tokens) + 1),  # was BeamParser
    ]

    # Run the parsers on the tokenized sentence.
    times = []
    average_p = []
    num_parses = []
    all_parses = {}
    for parser in parsers:
        safe_print(f"\ns: {sent}\nparser: {parser}\ngrammar: {grammar}")
        parser.trace(3)
        t = time.time()
        parses = list(parser.parse(tokens))
        times.append(time.time() - t)
        p = reduce(lambda a, b: a + b.prob(), parses, 0) / len(parses) if parses else 0
        average_p.append(p)
        num_parses.append(len(parses))
        for p in parses:
            all_parses[p.freeze()] = 1

    # Print some summary statistics
    safe_print()
    safe_print("       Parser      Beam | Time (secs)   # Parses   Average P(parse)")
    safe_print("------------------------+------------------------------------------")
    for i in range(len(parsers)):
        safe_print(
            "%18s %4d |%11.4f%11d%19.14f"
            % (
                parsers[i].__class__.__name__,
                parsers[i].beam_size,
                times[i],
                num_parses[i],
                average_p[i],
            )
        )
    parses = all_parses.keys()
    if parses:
        p = reduce(lambda a, b: a + b.prob(), parses, 0) / len(parses)
    else:
        p = 0
    safe_print("------------------------+------------------------------------------")
    safe_print("%18s      |%11s%11d%19.14f" % ("(All Parses)", "n/a", len(parses), p))

    if draw_parses is None:
        # Ask the user if we should draw the parses.
        safe_print()
        safe_print("Draw parses (y/n)? ", end=" ")
        draw_parses = sys.stdin.readline().strip().lower().startswith("y")
    if draw_parses:
        from nltk.draw.tree import draw_trees

        safe_print("  please wait...")
        draw_trees(*parses)

    if print_parses is None:
        # Ask the user if we should print the parses.
        safe_print()
        safe_print("Print parses (y/n)? ", end=" ")
        print_parses = sys.stdin.readline().strip().lower().startswith("y")
    if print_parses:
        for parse in parses:
            safe_print(parse)


if __name__ == "__main__":
    demo()
