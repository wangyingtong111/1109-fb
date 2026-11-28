# Multi-Word Expression tokenizer
#
# Copyright (C) 2001-2026 NLTK Project
# Author: Rob Malouf <rmalouf@mail.sdsu.edu>
# URL: <https://www.nltk.org/>
# For license information, see LICENSE.TXT

"""
Multi-Word Expression Tokenizer

A ``MWETokenizer`` takes a string which has already been divided into tokens and
retokenizes it, merging multi-word expressions into single tokens, using a lexicon
of MWEs:


    >>> from nltk.tokenize import MWETokenizer

    >>> tokenizer = MWETokenizer([('a', 'little'), ('a', 'little', 'bit'), ('a', 'lot')])
    >>> tokenizer.add_mwe(('in', 'spite', 'of'))

    >>> tokenizer.tokenize('Testing testing testing one two three'.split())
    ['Testing', 'testing', 'testing', 'one', 'two', 'three']

    >>> tokenizer.tokenize('This is a test in spite'.split())
    ['This', 'is', 'a', 'test', 'in', 'spite']

    >>> tokenizer.tokenize('In a little or a little bit or a lot in spite of'.split())
    ['In', 'a_little', 'or', 'a_little_bit', 'or', 'a_lot', 'in_spite_of']

When the tokenizer is created with ``weighted=True``, MWEs may carry
confidence weights and the tokenizer performs a full-sentence weighted
segmentation instead of greedy longest matching.  Weights are supplied
via a dictionary or via ``add_mwe``; MWEs without an explicit weight
default to weight 1, and words left unmerged contribute weight 0:

    >>> tokenizer = MWETokenizer({('a', 'b'): 4, ('a',): 0, ('c', 'd'): 4}, weighted=True)
    >>> tokenizer.tokenize('a b c d'.split())
    ['a_b', 'c_d']

Adding a longer MWE does not change the result unless it raises the
total weight of the best segmentation:

    >>> tokenizer.add_mwe(('a', 'b', 'c'), weight=5)
    >>> tokenizer.tokenize('a b c d'.split())
    ['a_b', 'c_d']

"""

from nltk.tokenize.api import TokenizerI
from nltk.util import Trie


class MWETokenizer(TokenizerI):
    """A tokenizer that processes tokenized text and merges multi-word expressions
    into single tokens.
    """

    def __init__(self, mwes=None, separator="_", weighted=False):
        """Initialize the multi-word tokenizer with a list of expressions and a
        separator

        :type mwes: list(list(str)) or dict(tuple(str): float)
        :param mwes: A sequence of multi-word expressions to be merged, where
            each MWE is a sequence of strings.  In weighted mode, a dictionary
            mapping each MWE (as a tuple of strings) to its confidence weight
            may be given instead.
        :type separator: str
        :param separator: String that should be inserted between words in a multi-word
            expression token. (Default is '_')
        :type weighted: bool
        :param weighted: If True, perform a full-sentence weighted segmentation
            that maximizes the total weight of the merged MWEs, leaving
            non-participating words unmerged.  If False (the default), use
            greedy longest-match tokenization and ignore weights.

        """
        self._separator = separator
        self._weighted = weighted
        self._weights = {}
        self._mwes = Trie()
        if not mwes:
            return
        if isinstance(mwes, dict):
            for mwe, weight in mwes.items():
                self.add_mwe(mwe, weight=weight)
        else:
            for mwe in mwes:
                self.add_mwe(mwe)

    def add_mwe(self, mwe, weight=None):
        """Add a multi-word expression to the lexicon (stored as a word trie)

        We use ``util.Trie`` to represent the trie. Its form is a dict of dicts.
        The key True marks the end of a valid MWE.

        :param mwe: The multi-word expression we're adding into the word trie
        :type mwe: tuple(str) or list(str)
        :param weight: Optional confidence weight for the expression, used only
            in weighted mode.  MWEs without an explicit weight default to
            weight 1.  Re-adding an MWE updates its weight.
        :type weight: float

        :Example:

        >>> tokenizer = MWETokenizer()
        >>> tokenizer.add_mwe(('a', 'b'))
        >>> tokenizer.add_mwe(('a', 'b', 'c'))
        >>> tokenizer.add_mwe(('a', 'x'))
        >>> expected = {'a': {'x': {True: None}, 'b': {True: None, 'c': {True: None}}}}
        >>> tokenizer._mwes == expected
        True

        """
        self._mwes.insert(mwe)
        if weight is not None:
            self._weights[tuple(mwe)] = weight

    def tokenize(self, text):
        """

        :param text: A list containing tokenized text
        :type text: list(str)
        :return: A list of the tokenized text with multi-words merged together
        :rtype: list(str)

        :Example:

        >>> tokenizer = MWETokenizer([('hors', "d'oeuvre")], separator='+')
        >>> tokenizer.tokenize("An hors d'oeuvre tonight, sir?".split())
        ['An', "hors+d'oeuvre", 'tonight,', 'sir?']

        """
        if self._weighted:
            return self._tokenize_weighted(text)

        i = 0
        n = len(text)
        result = []

        while i < n:
            if text[i] in self._mwes:
                # possible MWE match
                j = i
                trie = self._mwes
                last_match = -1
                while j < n and text[j] in trie:  # and len(trie[text[j]]) > 0 :
                    trie = trie[text[j]]
                    j = j + 1
                    if Trie.LEAF in trie:
                        last_match = j
                else:
                    if last_match > -1:
                        j = last_match

                    if Trie.LEAF in trie or last_match > -1:
                        # success!
                        result.append(self._separator.join(text[i:j]))
                        i = j
                    else:
                        # no match, so backtrack
                        result.append(text[i])
                        i += 1
            else:
                result.append(text[i])
                i += 1
        return result

    def _tokenize_weighted(self, text):
        """Tokenize text by finding the segmentation into MWEs and unmerged
        words with the highest total weight.

        Ties between segmentations of equal weight are broken
        deterministically: at the first position where two segmentations
        differ, the one whose segment starts earlier wins, and segments
        starting at the same position are ordered by decreasing length.
        The result therefore depends only on the set of MWEs and their
        weights, not on insertion order.
        """
        n = len(text)
        # best[i] = (total weight, tuple of segment lengths) for text[i:].
        # Comparing these tuples compares total weight first, then segment
        # lengths lexicographically, preferring the longer segment at the
        # first differing boundary.
        best = [None] * (n + 1)
        best[n] = (0, ())
        for i in range(n - 1, -1, -1):
            # Leave text[i] unmerged (weight 0, segment of length 1).
            tail_weight, tail_lengths = best[i + 1]
            choice = (tail_weight, (1,) + tail_lengths)
            # Try every MWE match starting at position i.
            trie = self._mwes
            j = i
            while j < n and text[j] in trie:
                trie = trie[text[j]]
                j += 1
                if Trie.LEAF in trie:
                    weight = self._weights.get(tuple(text[i:j]), 1)
                    tail_weight, tail_lengths = best[j]
                    candidate = (weight + tail_weight, (j - i,) + tail_lengths)
                    if candidate > choice:
                        choice = candidate
            best[i] = choice

        result = []
        i = 0
        for length in best[0][1]:
            result.append(self._separator.join(text[i : i + length]))
            i += length
        return result
