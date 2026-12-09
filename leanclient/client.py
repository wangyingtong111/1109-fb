from collections import defaultdict
from dataclasses import replace
import re
from typing import Any, Iterable, Mapping, Sequence

from leanclient.hints import (
    HintCheck,
    HintOptions,
    HintResult,
    bounded_minimal_search,
    extract_current_namespace,
    extract_goal_hypotheses,
    extract_local_declarations_with_lines,
    normalize_fact,
    parse_simp_facts,
    render_simp_hint,
)
from leanclient.info_tree import parse_info_tree
from leanclient.single_file_client import SingleFileClient

from .base_client import BaseLeanLSPClient
from .file_manager import LSPFileManager
from .utils import (
    SYMBOL_KIND_MAP,
    DocumentContentChange,
    experimental,
    extract_widgets_from_interactive_diag,
    get_diagnostics_in_range,
)


class LeanLSPClient(LSPFileManager, BaseLeanLSPClient):
    """LeanLSPClient is a thin wrapper around the Lean language server.

    It allows interaction with a subprocess running `lake serve` via the `Language Server Protocol (LSP) <https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/>`_.
    This wrapper is blocking, it waits until the language server responds.

    NOTE:
        Your **project_path** is the root folder of a Lean project where `lakefile.toml` is located.
        This is where `lake build` and `lake serve` are run.

        All file paths are **relative** to the project_path.

        E.g. ".lake/packages/mathlib/Mathlib/Init.lean" can be a valid path.

        To control logging output, configure the 'leanclient' logger:

        .. code-block:: python

            import logging
            logging.getLogger('leanclient').setLevel(logging.WARNING)  # Show warnings and errors
            logging.getLogger('leanclient').setLevel(logging.DEBUG)    # Show all messages

    Args:
        project_path (str): Path to the root folder of a Lean project.
        max_opened_files (int): Maximum number of files to keep open at once. Defaults to 4.
        initial_build (bool): Whether to run `lake build` on initialization. Defaults to False. The Lean LSP server does not require a build to function - it will build dependencies on-demand when files are opened.
        prevent_cache_get (bool): Prevent automatic `lake exe cache get` for mathlib projects. Defaults to False. Useful for tests to avoid repeated cache downloads.
    """

    def __init__(
        self,
        project_path: str,
        max_opened_files: int = 4,
        initial_build: bool = False,
        prevent_cache_get: bool = False,
    ):
        BaseLeanLSPClient.__init__(self, project_path, initial_build, prevent_cache_get)
        LSPFileManager.__init__(self, max_opened_files)

    def create_file_client(self, file_path: str) -> SingleFileClient:
        """Create a SingleFileClient for a file.

        Args:
            file_path (str): Relative file path.

        Returns:
            SingleFileClient: A client for interacting with a single file.
        """
        return SingleFileClient(self, file_path)

    def get_completions(self, path: str, line: int, character: int) -> list:
        """Get completion items at a file position.

        The :guilabel:`textDocument/completion` method in LSP provides context-aware code completion suggestions at a specified cursor position.
        It returns a list of possible completions for partially typed code, suggesting continuations.

        Note:
            The _uri field is added by leanclient to enable later resolution. It is not part of the LSP response.

        More information:

        - LSP Docs: `Completion Request <https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/#textDocument_completion>`_
        - Lean Source: `FileWorker.lean <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/FileWorker.lean#L616>`_

        Example response:

        .. code-block:: python

            [
                {'_uri': 'LeanTestProject/Basic.lean',
                'data': ['LeanTestProject.Basic', 9, 15, 0, 'cNat.dvd_add_left'],
                'kind': 23,
                'label': 'dvd_add_left'},
                # ...
            ]

        Args:
            path (str): Relative file path.
            line (int): Line number.
            character (int): Character number.

        Returns:
            list: Completion items.
        """
        resp = self._send_request(
            path,
            "textDocument/completion",
            {
                "position": {"line": line, "character": character},
                "context": {"triggerKind": 1},
            },
        )
        items = resp["items"]  # NOTE: We discard `isIncomplete` for now
        # We add the original file URI so we can resolve later
        for item in items:
            item["_uri"] = path
        return items

    def get_completion_item_resolve(self, item: dict) -> str:
        """Resolve a completion item.

        The :guilabel:`completionItem/resolve` method in LSP is used to resolve additional information for a completion item.

        More information:

        - LSP Docs: `Completion Item Resolve Request <https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/#completionItem_resolve>`_
        - Lean Source: `ImportCompletion.lean <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/Completion/ImportCompletion.lean#L130>`_

        Example response:

        .. code-block:: python

            # Input item
            {"label": "add_lt_of_lt_sub'", ...}

            # Detail is:
            "b < c - a → a + b < c"

        Args:
            item (dict): Completion item.

        Returns:
            str: Additional detail about the completion item.

        """
        return self._send_request(item["_uri"], "completionItem/resolve", item)[
            "detail"
        ]

    def get_hover(self, path: str, line: int, character: int) -> dict | None:
        """Get hover information at a cursor position.

        The :guilabel:`textDocument/hover` method in LSP retrieves hover information,
        providing details such as type information, documentation, or other relevant data about the symbol under the cursor.

        More information:

        - LSP Docs: `Hover Request <https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/#textDocument_hover>`_
        - Lean Source: `RequestHandling.lean\u200b\u200c <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/FileWorker/RequestHandling.lean#L77₀>`_

        Example response:

        .. code-block:: python

            {
                "range": {
                    "start": {"line": 4, "character": 2},
                    "end": {"line": 4, "character": 8}
                },
                "contents": {
                    "value": "The left hand side of an induction arm, `| foo a b c` or `| @foo a b c`\\nwhere `foo` is a constructor of the inductive type and `a b c` are the arguments\\nto the constructor.\\n",
                    "kind": "markdown"
                }
            }

        Args:
            path (str): Relative file path.
            line (int): Line number.
            character (int): Character number.

        Returns:
            dict: Hover information or None if no hover information is available.
        """
        return self._send_request(
            path,
            "textDocument/hover",
            {"position": {"line": line, "character": character}},
        )

    def get_declarations(self, path: str, line: int, character: int) -> list:
        """Get locations of declarations at a file position.

        The :guilabel:`textDocument/declaration` method in LSP retrieves the declaration location of a symbol at a specified cursor position.

        More information:

        - LSP Docs: `Goto Declaration Request <https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/#textDocument_declaration>`_
        - Lean Source: `Watchdog.lean\u200b\u200b\u200b <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/Watchdog.lean#L911>`_

        Example response:

        .. code-block:: python

             [{
                'originSelectionRange': {
                    'end': {'character': 7, 'line': 6},
                    'start': {'character': 4, 'line': 6}
                },
                'targetRange': {
                    'end': {'character': 21, 'line': 370},
                    'start': {'character': 0, 'line': 365}
                },
                'targetSelectionRange': {
                    'end': {'character': 6, 'line': 370},
                    'start': {'character': 0, 'line': 370}
                },
                'targetUri': 'file://...'
            }]

        Args:
            path (str): Relative file path.
            line (int): Line number.
            character (int): Character number.

        Returns:
            list: Locations.
        """
        return self._send_request(
            path,
            "textDocument/declaration",
            {"position": {"line": line, "character": character}},
        )

    def get_definitions(self, path: str, line: int, character: int) -> list:
        """Get location of symbol definition at a file position.

        The :guilabel:`textDocument/definition` method in LSP retrieves the definition location of a symbol at a specified cursor position.
        Find implementations or definitions of variables, functions, or types within the codebase.

        More information:

        - LSP Docs: `Goto Definition Request <https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/#textDocument_definition>`_
        - Lean Source: `Watchdog.lean\u200b\u200b\u200b\u200b <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/Watchdog.lean#L911>`_

        Example response:

        .. code-block:: python

             [{
                'originSelectionRange': {
                    'end': {'character': 7, 'line': 6},
                    'start': {'character': 4, 'line': 6}
                },
                'targetRange': {
                    'end': {'character': 21, 'line': 370},
                    'start': {'character': 0, 'line': 365}
                },
                'targetSelectionRange': {
                    'end': {'character': 6, 'line': 370},
                    'start': {'character': 0, 'line': 370}
                },
                'targetUri': 'file://...'
            }]

        Args:
            path (str): Relative file path.
            line (int): Line number.
            character (int): Character number.

        Returns:
            list: Locations.
        """
        return self._send_request(
            path,
            "textDocument/definition",
            {"position": {"line": line, "character": character}},
        )

    def get_references(
        self,
        path: str,
        line: int,
        character: int,
        include_declaration: bool = False,
        max_retries: int = 3,
        retry_delay: float = 0.001,
    ) -> list:
        """Get locations of references to a symbol at a file position.

        In LSP, the :guilabel:`textDocument/references` method provides the locations of all references to a symbol at a given cursor position.

        More information:

        - LSP Docs: `Find References Request <https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/#textDocument_references>`_
        - Lean Source: `Watchdog.lean\u200b <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/Watchdog.lean#L528>`_

        Example response:

        .. code-block:: python

            [
                {
                    'range': {
                        'end': {'character': 14, 'line': 7},
                        'start': {'character': 12, 'line': 7}
                    },
                    'uri': 'file://...'
                },
                # ...
            ]

        Args:
            path (str): Relative file path.
            line (int): Line number.
            character (int): Character number.
            include_declaration (bool): Whether to include the declaration itself in the results. Defaults to False.
            max_retries (int): Number of times to retry if no new results were found. Defaults to 3.
            retry_delay (float): Time to wait between retries. Defaults to 0.001.

        Returns:
            list: Locations.
        """
        return self._send_request_retry(
            path,
            "textDocument/references",
            {
                "position": {"line": line, "character": character},
                "context": {"includeDeclaration": include_declaration},
            },
            max_retries,
            retry_delay,
        )

    def get_type_definitions(self, path: str, line: int, character: int) -> list:
        """Get locations of type definition of a symbol at a file position.

        The :guilabel:`textDocument/typeDefinition` method in LSP returns the location of a symbol's type definition based on the cursor's position.

        More information:

        - LSP Docs: `Goto Type Definition Request <https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/#textDocument_typeDefinition>`_
        - Lean Source: `RequestHandling.lean <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/FileWorker/RequestHandling.lean#L245>`_

        Example response:

        .. code-block:: python

             [{
                'originSelectionRange': {
                    'end': {'character': 7, 'line': 6},
                    'start': {'character': 4, 'line': 6}
                },
                'targetRange': {
                    'end': {'character': 21, 'line': 370},
                    'start': {'character': 0, 'line': 365}
                },
                'targetSelectionRange': {
                    'end': {'character': 6, 'line': 370},
                    'start': {'character': 0, 'line': 370}
                },
                'targetUri': 'file://...'
            }]

        Args:
            path (str): Relative file path.
            line (int): Line number.
            character (int): Character number.

        Returns:
            list: Locations.
        """
        return self._send_request(
            path,
            "textDocument/typeDefinition",
            {"position": {"line": line, "character": character}},
        )

    def get_document_highlights(self, path: str, line: int, character: int) -> list:
        """Get highlight ranges for a symbol at a file position.

        The :guilabel:`textDocument/documentHighlight` method in LSP returns the highlighted range at a specified cursor position.

        More information:

        - LSP Docs: `Document Highlight Request <https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/#textDocument_documentHighlight>`_
        - Lean Source: `RequestHandling.lean\u200b <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/FileWorker/RequestHandling.lean#L324>`_

        Example response:

        .. code-block:: python

                [{
                    'range': {
                        'start': {'line': 5, 'character': 10},
                        'end': {'line': 5, 'character': 15}
                    },
                    'kind': 1
                }]

        Args:
            path (str): Relative file path.
            line (int): Line number.
            character (int): Character number.

        Returns:
            list: Document highlights.
        """

        return self._send_request(
            path,
            "textDocument/documentHighlight",
            {"position": {"line": line, "character": character}},
        )

    def get_document_symbols(self, path: str) -> list:
        """Get all document symbols in a document.

        The :guilabel:`textDocument/documentSymbol` method in LSP retrieves all symbols within a document, providing their names, kinds, and locations.

        More information:

        - LSP Docs: `Document Symbol Request <https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/#textDocument_documentSymbol>`_
        - Lean Source: `RequestHandling.lean\u200c <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/FileWorker/RequestHandling.lean#L387>`_
        - Symbol kinds are defined in `LanguageFeatures.lean\u200c <https://github.com/leanprover/lean4/blob/master/src/Lean/Data/Lsp/LanguageFeatures.lean#L143>`_

        Example response:

        .. code-block:: python

            [
                {
                    'kind': 'method',
                    'name': 'add_zero_custom',
                    'range': {
                        'end': {'character': 25, 'line': 9},
                        'start': {'character': 0, 'line': 1}
                    },
                    'selectionRange': {
                        'end': {'character': 23, 'line': 1},
                        'start': {'character': 8, 'line': 1}}
                },
                # ...
            ]

        Args:
            path (str): Relative file path.

        Returns:
            list: Document symbols.
        """
        uri, version = self._ensure_file_processed(path)
        params = {"textDocument": {"uri": uri, "version": version}}
        response = self._send_request_sync("textDocument/documentSymbol", params)

        for symbol in response:
            if isinstance(symbol["kind"], int):
                symbol["kind"] = SYMBOL_KIND_MAP.get(symbol["kind"], "unknown")
        return response

    def get_semantic_tokens(self, path: str) -> list:
        """Get semantic tokens for the entire document.

        The :guilabel:`textDocument/semanticTokens/full` method in LSP returns semantic tokens for the entire document.

        Tokens are formated as: [line, char, length, token_type]

        See :meth:`get_semantic_tokens_range` for limiting to parts of a document.

        More information:

        - LSP Docs: `Semantic Tokens Full Request <https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/#semanticTokens_fullRequest>`_
        - Lean Source: `RequestHandling.lean\u200d <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/FileWorker/RequestHandling.lean#L573>`_

        Example response:

        .. code-block:: python

            [
                [1, 0, 7, "keyword"],
                [1, 25, 1, "variable"],
                [1, 36, 1, "variable"],
                # ...
            ]

        Args:
            path (str): Relative file path.

        Returns:
            list: Semantic tokens.
        """
        res = self._send_request(path, "textDocument/semanticTokens/full", {})
        return self.token_processor(res["data"])

    def get_semantic_tokens_range(
        self,
        path: str,
        start_line: int,
        start_character: int,
        end_line: int,
        end_character: int,
    ) -> list:
        """Get semantic tokens for a range in a document.

        See :meth:`get_semantic_tokens_full` for more information.

        Args:
            path (str): Relative file path.
            start_line (int): Start line.
            start_character (int): Start character.
            end_line (int): End line.
            end_character (int): End character.

        Returns:
            list: Semantic tokens.
        """
        res = self._send_request(
            path,
            "textDocument/semanticTokens/range",
            {
                "range": {
                    "start": {"line": start_line, "character": start_character},
                    "end": {"line": end_line, "character": end_character},
                }
            },
        )
        return self.token_processor(res["data"])

    def get_folding_ranges(self, path: str) -> list:
        """Get folding ranges in a document.

        The :guilabel:`textDocument/foldingRange` method in LSP returns folding ranges in a document.

        More information:

        - LSP Docs: `Folding Range Request <https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/#textDocument_foldingRange>`_
        - Lean Source: `RequestHandling.lean\u200f <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/FileWorker/RequestHandling.lean#L615>`_

        Example response:

        .. code-block:: python

            [
                {
                    'startLine': 0,
                    'endLine': 1,
                    'kind': 'region'
                },
                # ...
            ]

        Args:
            path (str): Relative file path.

        Returns:
            list: Folding ranges.
        """
        uri, version = self._ensure_file_processed(path)
        params = {"textDocument": {"uri": uri, "version": version}}
        return self._send_request_sync("textDocument/foldingRange", params)

    @experimental
    def get_call_hierarchy_items(self, path: str, line: int, character: int) -> list:
        """Get call hierarchy items at a file position.

        The :guilabel:`textDocument/prepareCallHierarchy` method in LSP retrieves call hierarchy items at a specified cursor position.
        Use a call hierarchy item to get the incoming and outgoing calls: :meth:`get_call_hierarchy_incoming` and :meth:`get_call_hierarchy_outgoing`.

        More Information:

        - LSP Docs: `Prepare Call Hierarchy Request <https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/#textDocument_prepareCallHierarchy>`_
        - Lean Source: `Watchdog.lean\u200d <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/Watchdog.lean#L611>`_

        Example response:

        .. code-block:: python

            [
                {
                    'data': {'module': 'LeanTestProject.Basic', 'name': 'add_zero_custom'},
                    'kind': 14,
                    'name': 'add_zero_custom',
                    'range': {'end': {'character': 23, 'line': 1},
                                'start': {'character': 8, 'line': 1}},
                    'selectionRange': {'end': {'character': 23, 'line': 1},
                                        'start': {'character': 8, 'line': 1}},
                    'uri': 'file://...'
                }
            ]

        Args:
            path (str): Relative file path.
            line (int): Line number.
            character (int): Character number.

        Returns:
            list: Call hierarchy items.
        """
        # Ensure diagnostics are up-to-date so the server has processed the file.
        self.get_diagnostics(path)

        return self._send_request(
            path,
            "textDocument/prepareCallHierarchy",
            {"position": {"line": line, "character": character}},
        )

    @experimental
    def get_call_hierarchy_incoming(self, item: dict) -> list:
        """Get call hierarchy items that call a symbol.

        The :guilabel:`callHierarchy/incomingCalls` method in LSP retrieves incoming call hierarchy items for a specified item.
        Use :meth:`get_call_hierarchy_items` first to get an item.

        More Information:

        - LSP Docs: `Incoming Calls Request <https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/#callHierarchy_incomingCalls>`_
        - Lean Source: `Watchdog.lean\u200e <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/Watchdog.lean#L624>`_

        Example response:

        .. code-block:: python

            [
                {
                    'from': {
                        'data': {'module': 'Mathlib.Data.Finset.Card', 'name': 'Finset.exists_eq_insert_iff'},
                        'kind': 14,
                        'name': 'Finset.exists_eq_insert_iff',
                        'range': {'end': {'character': 39, 'line': 630},
                                    'start': {'character': 0, 'line': 618}},
                        'selectionRange': {'end': {'character': 28, 'line': 618},
                                            'start': {'character': 8, 'line': 618}},
                        'uri': 'file://...'
                    },
                    'fromRanges': [{'end': {'character': 36, 'line': 630},
                                    'start': {'character': 10, 'line': 630}}]
                },
                # ...
            ]

        Args:
            item (dict): The call hierarchy item.

        Returns:
            list: Incoming call hierarchy items.
        """
        return self._send_request(
            self._uri_to_local(item["uri"]),
            "callHierarchy/incomingCalls",
            {"item": item},
        )

    @experimental
    def get_call_hierarchy_outgoing(self, item: dict) -> list:
        """Get outgoing call hierarchy items for a given item.

        The :guilabel:`callHierarchy/outgoingCalls` method in LSP retrieves outgoing call hierarchy items for a specified item.
        Use :meth:`get_call_hierarchy_items` first to get an item.

        More Information:

        - LSP Docs: `Outgoing Calls Request <https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/#callHierarchy_outgoingCalls>`_
        - Lean Source: `Watchdog.lean\u200f <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/Watchdog.lean#L676>`_

        Example response:

        .. code-block:: python

            [
                {
                    'fromRanges': [{'end': {'character': 52, 'line': 184},
                                    'start': {'character': 48, 'line': 184}},
                                    {'end': {'character': 66, 'line': 184},
                                    'start': {'character': 62, 'line': 184}}],
                    'to': {'data': {'module': 'Mathlib.Data.Finset.Insert', 'name': 'Finset.cons'},
                            'kind': 14,
                            'name': 'Finset.cons',
                            'range': {'end': {'character': 8, 'line': 234},
                                    'start': {'character': 4, 'line': 234}},
                            'selectionRange': {'end': {'character': 8, 'line': 234},
                                            'start': {'character': 4, 'line': 234}},
                            'uri': 'file://...'}
                }
            ]

        Args:
            item (dict): The call hierarchy item.

        Returns:
            list: Outgoing call hierarchy items.
        """
        return self._send_request(
            self._uri_to_local(item["uri"]),
            "callHierarchy/outgoingCalls",
            {"item": item},
        )

    def get_goal(self, path: str, line: int, character: int) -> dict | None:
        """Get proof goal at a file position.

        :guilabel:`$/lean/plainGoal` is a custom lsp request that returns the proof goal at a specified cursor position.

        In the VSCode `Lean Infoview`, this is shown as `Tactic state`.

        Use :meth:`get_term_goal` to get term goal.

        More information:

        - Lean Source: `RequestHandling.lean\u200a\u200f <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/FileWorker/RequestHandling.lean#L285>`_

        Note:

            - Returns ``{'goals': [], 'rendered': 'no goals'}`` if there are no goals left 🎉.
            - Returns ``None`` if there are no goals at the position.

        Example response:

        .. code-block:: python

            {
                "goals": [
                    "case succ\\nn' : Nat\\nih : n' + 0 = n'\\n⊢ (n' + 0).succ + 0 = (n' + 0).succ"
                ],
                "rendered": "```lean\\ncase succ\\nn' : Nat\\nih : n' + 0 = n'\\n⊢ (n' + 0).succ + 0 = (n' + 0).succ\\n```"
            }

        Args:
            path (str): Relative file path.
            line (int): Line number.
            character (int): Character number.

        Returns:
            dict | None: Proof goals at the position.
        """
        return self._send_request(
            path,
            "$/lean/plainGoal",
            {"position": {"line": line, "character": character}},
        )

    def get_term_goal(self, path: str, line: int, character: int) -> dict | None:
        """Get term goal at a file position.

        :guilabel:`$/lean/plainTermGoal` is a custom lsp request that returns the term goal at a specified cursor position.

        In the VSCode `Lean Infoview`, this is shown as `Expected type`.

        Use :meth:`get_goal` for the full proof goal.

        More information:

        - Lean Source: `RequestHandling.lean\u200a\u200b <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/FileWorker/RequestHandling.lean#L316>`_

        Note:

            Returns ``None`` if there are is no term goal at the position.

        Example response:

        .. code-block:: python

            {
                'range': {
                    'start': {'line': 9, 'character': 8},
                    'end': {'line': 9, 'character': 20}
                },
                'goal': "n' : Nat\\nih : n' + 0 = n'\\n⊢ ∀ (n m : Nat), n + m.succ = (n + m).succ"
            }

        Args:
            path (str): Relative file path.
            line (int): Line number.
            character (int): Character number.

        Returns:
            dict | None: Term goal at the position.
        """
        return self._send_request(
            path,
            "$/lean/plainTermGoal",
            {"position": {"line": line, "character": character}},
        )

    def get_code_actions(
        self,
        path: str,
        start_line: int,
        start_character: int,
        end_line: int,
        end_character: int,
        max_retries: int = 3,
        retry_delay: float = 0.001,
        *,
        minimal_hint: bool = False,
        minimum_hint: bool = False,
        hint: bool = False,
        return_hint: bool = False,
        hint_options: HintOptions | None = None,
        allowed_facts: Sequence[str] | None = None,
        excluded_facts: Sequence[str] | None = None,
        forbidden_facts: Sequence[str] | None = None,
        local_facts: Sequence[str] | None = None,
        dependencies: Mapping[str, Iterable[str]] | None = None,
        max_kernel_requests: int | None = None,
        max_checks: int | None = None,
        budget: int | None = None,
        max_queries: int | None = None,
        include_local_context: bool | None = None,
        hint_timeout: float | None = None,
        tactic: str | None = None,
        namespace: str | None = None,
        local_facts_always_allowed: bool = False,
        include_empty: bool = False,
        **kwargs: Any,
    ) -> list | HintResult:
        """Get code actions for a text range.

        The :guilabel:`textDocument/codeAction` method in LSP returns a list of commands that can be executed to fix or improve the code.

        You can resolve the returned code actions using :meth:`get_code_action_resolve`.
        Finally you can apply the resolved code action using :meth:`apply_code_action_resolve`.

        More information:

        - LSP Docs: `Code Action Request <https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/#textDocument_codeAction>`_
        - Lean Source: `Basic.lean <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/CodeActions/Basic.lean#L116>`_

        Example response:

        .. code-block:: python

            [
                {
                    'title': 'Update #guard_msgs with tactic output',
                    'kind': 'quickfix',
                    'isPreferred': True,
                    'data': {
                        'providerResultIndex': 0,
                        'providerName': 'Lean.CodeAction.cmdCodeActionProvider',
                        'params': {
                            'textDocument': {
                                'uri': 'file:///home/ooo/Code/leanclient/.test_env/LeanTestProject/Basic.lean'
                            },
                            'range': {
                                'start': {'line': 12, 'character': 8},
                                'end': {'line': 12, 'character': 18}
                            },
                            'context': {
                                'triggerKind': 1,
                                'diagnostics': [
                                    {
                                        'source': 'Lean 4',
                                        'severity': 3,
                                        'range': {
                                            'start': {'line': 12, 'character': 37},
                                            'end': {'line': 12, 'character': 42}
                                        },
                                        'message': '1',
                                        'fullRange': {
                                            'start': {'line': 12, 'character': 37},
                                            'end': {'line': 12, 'character': 42}
                                        }
                                    },
                                    {
                                        'source': 'Lean 4',
                                        'severity': 1,
                                        'range': {
                                            'start': {'line': 12, 'character': 15},
                                            'end': {'line': 12, 'character': 26}
                                        },
                                        'message': '❌️ Docstring on `#guard_msgs` does not match generated message:\\n\\ninfo: 1',
                                        'fullRange': {
                                            'start': {'line': 12, 'character': 15},
                                            'end': {'line': 12, 'character': 26}
                                        }
                                    }
                                ]
                            }
                        }
                    }
                }
            ]

        Args:
            path (str): Relative file path.
            start_line (int): Start line.
            start_character (int): Start character.
            end_line (int): End line.
            end_character (int): End character.
            max_retries (int): Number of times to retry if no new results were found. Defaults to 3.
            retry_delay (float): Time to wait between retries. Defaults to 0.001.
            minimal_hint (bool): Return a bounded minimum-hint result.
            return_hint (bool): Alias for ``minimal_hint``.
            hint_options (HintOptions | None): Policy and budget object.
                Explicit keyword arguments override its fields.
            allowed_facts (list[str] | None): Auxiliary names permitted in a
                hint.  ``None`` permits the local declarations and the
                original suggestion.
            excluded_facts (list[str] | None): Names that may not enter a hint,
                directly or through ``dependencies``.
            forbidden_facts (list[str] | None): Alias combined into
                ``excluded_facts``.
            local_facts (list[str] | None): Additional facts known to be in
                the target's local context.
            dependencies (dict[str, list[str]] | None): Course dependency
                graph.  A fact whose transitive closure contains an excluded
                name is not legal.
            max_kernel_requests (int | None): Maximum number of actual kernel
                checks.  Defaults to the hint options value (32).
            max_checks (int | None): Alias for ``max_kernel_requests``.
            budget (int | None): Alias for ``max_kernel_requests``.
            include_local_context (bool | None): Discover declarations and
                hypotheses visible at the target.  Defaults to the option
                value, normally True.
            hint_timeout (float | None): Inactivity timeout for each
                diagnostics wait.
            tactic (str | None): Base tactic used to render the hint.
            namespace (str | None): Current namespace used to resolve short
                names.  It is discovered from the source when omitted.
            local_facts_always_allowed (bool): Treat discovered hypotheses as
                part of the local context even when ``allowed_facts`` is a
                strict declaration whitelist.
            include_empty (bool): Also test the zero-fact ``simp only []``
                candidate.

        Returns:
            list | HintResult: Code actions, or their minimum-hint wrapper.
        """
        aliases = dict(kwargs)

        def take_alias(*names: str):
            for name in names:
                if name in aliases:
                    return aliases.pop(name)
            return None

        def as_hint_options(value):
            if value is None or isinstance(value, HintOptions):
                return value
            if isinstance(value, Mapping):
                return HintOptions(**dict(value))
            return value

        if initial_hint_options := take_alias("hint_policy", "policy"):
            if hint_options is None:
                hint_options = as_hint_options(initial_hint_options)
        hint_options = as_hint_options(hint_options)
        minimal_hint = minimal_hint or bool(
            take_alias(
                "minimal",
                "shortest",
                "hints",
                "with_hint",
                "with_hints",
                "return_minimal_hint",
                "return_minimum_hint",
            )
        )
        if allowed_facts is None:
            allowed_facts = take_alias("allowed", "visible_facts")
        if excluded_facts is None:
            excluded_facts = take_alias("excluded", "forbidden")
        if local_facts is None:
            local_facts = take_alias("local", "local_context")
        if dependencies is None:
            dependencies = take_alias(
                "deps", "dependency_graph", "dependency_map", "visibility"
            )
        if max_kernel_requests is None:
            max_kernel_requests = take_alias(
                "max_requests", "kernel_budget", "max_kernel_checks", "query_budget"
            )
        if hint_timeout is None:
            hint_timeout = take_alias("timeout", "diagnostics_timeout")
        if tactic is None:
            tactic = take_alias("hint_tactic")
        if namespace is None:
            namespace = take_alias("current_namespace")
        include_empty = include_empty or bool(take_alias("check_empty"))

        if aliases:
            unknown = ", ".join(sorted(aliases))
            raise TypeError(f"unexpected keyword argument(s): {unknown}")

        actions = self._get_code_actions_raw(
            path,
            start_line,
            start_character,
            end_line,
            end_character,
            max_retries,
            retry_delay,
        )

        explicit_excluded: list[str] = []
        if excluded_facts is not None:
            explicit_excluded.extend(excluded_facts)
        if forbidden_facts is not None:
            explicit_excluded.extend(forbidden_facts)

        request_budget = next(
            (
                value
                for value in (max_kernel_requests, max_checks, budget, max_queries)
                if value is not None
            ),
            None,
        )
        hint_mode = bool(
            minimal_hint
            or minimum_hint
            or hint
            or return_hint
            or hint_options is not None
            or request_budget is not None
            or allowed_facts is not None
            or excluded_facts is not None
            or forbidden_facts is not None
            or local_facts is not None
            or dependencies is not None
            or tactic is not None
            or namespace is not None
            or include_empty
            or local_facts_always_allowed
        )
        if not hint_mode:
            return actions

        options = hint_options or HintOptions()
        options = replace(
            options,
            allowed_facts=(
                tuple(allowed_facts)
                if allowed_facts is not None
                else options.allowed_facts
            ),
            excluded_facts=(
                tuple(explicit_excluded)
                if excluded_facts is not None or forbidden_facts is not None
                else options.excluded_facts
            ),
            local_facts=(
                tuple(local_facts) if local_facts is not None else options.local_facts
            ),
            dependencies=(
                dependencies if dependencies is not None else options.dependencies
            ),
            max_kernel_requests=(
                request_budget
                if request_budget is not None
                else options.max_kernel_requests
            ),
            include_local_context=(
                include_local_context
                if include_local_context is not None
                else options.include_local_context
            ),
            tactic=tactic if tactic is not None else options.tactic,
            timeout=hint_timeout if hint_timeout is not None else options.timeout,
            namespace=namespace if namespace is not None else options.namespace,
            local_facts_always_allowed=(
                local_facts_always_allowed
                or options.local_facts_always_allowed
            ),
            include_empty=include_empty or options.include_empty,
        )
        return self._get_minimal_hint(
            path,
            start_line,
            start_character,
            end_line,
            end_character,
            actions,
            options,
        )

    def _get_code_actions_raw(
        self,
        path: str,
        start_line: int,
        start_character: int,
        end_line: int,
        end_character: int,
        max_retries: int,
        retry_delay: float,
    ) -> list:
        return self._send_request_retry(
            path,
            "textDocument/codeAction",
            {
                "range": {
                    "start": {"line": start_line, "character": start_character},
                    "end": {"line": end_line, "character": end_character},
                },
                "context": {
                    "diagnostics": get_diagnostics_in_range(
                        self.get_diagnostics(path), start_line, end_line
                    ),
                    "triggerKind": 1,  # Doesn't come up in lean4 repo. 1 = Invoked: Completion was triggered by typing an identifier (24x7 code complete), manual invocation (e.g Ctrl+Space) or via API.
                },
            },
            max_retries,
            retry_delay,
        )

    @staticmethod
    def _code_action_simp_facts(action: dict) -> list[str]:
        if not isinstance(action, dict):
            return []
        for text in (action.get("newText"), action.get("title")):
            if isinstance(text, str):
                facts = parse_simp_facts(text)
                if facts:
                    return facts
        edit = action.get("edit")
        if isinstance(edit, dict):
            for document_change in edit.get("documentChanges", []):
                for text_edit in document_change.get("edits", []):
                    text = text_edit.get("newText")
                    if isinstance(text, str):
                        facts = parse_simp_facts(text)
                        if facts:
                            return facts
            for edits in (edit.get("changes") or {}).values():
                for text_edit in edits:
                    text = text_edit.get("newText")
                    if isinstance(text, str):
                        facts = parse_simp_facts(text)
                        if facts:
                            return facts
        return []

    @staticmethod
    def _replace_document_range(
        text: str,
        start_line: int,
        start_character: int,
        end_line: int,
        end_character: int,
        replacement: str,
    ) -> str:
        lines = text.splitlines(keepends=True)
        if start_line < 0 or end_line >= len(lines):
            raise ValueError("hint target range is outside the document")
        start_offset = sum(len(line) for line in lines[:start_line]) + start_character
        end_offset = sum(len(line) for line in lines[:end_line]) + end_character
        if end_offset < start_offset:
            raise ValueError("hint target range is reversed")
        return text[:start_offset] + replacement + text[end_offset:]

    @classmethod
    def _visible_declarations(
        cls, source: str, start_line: int
    ) -> tuple[list[str], str | None]:
        entries = extract_local_declarations_with_lines(source, start_line)
        if not entries:
            return [], extract_current_namespace(source, start_line)

        lines = source.splitlines()
        _, last_line = entries[-1]
        # A declaration whose proof contains the target must not be offered as
        # its own hint.  If another command starts before the target, however,
        # the last declaration belonged to an earlier example/theorem.
        between = lines[last_line + 1 : start_line]
        command = re.compile(
            r"^\s*(?:@\[[^\]]*\]\s*)*"
            r"(?:(?:private|protected|noncomputable|partial|unsafe|scoped)\s+)*"
            r"(?:theorem|lemma|def|abbrev|axiom|instance|opaque|example)\b"
        )
        has_new_command = any(command.match(text) for text in between)
        if start_line < len(lines) and command.match(lines[start_line]):
            has_new_command = True
        names = [name for name, _ in entries]
        if not has_new_command:
            names = names[:-1]
        return names, extract_current_namespace(source, start_line)

    @staticmethod
    def _suggestion_target_range(
        action: dict | None,
        start_line: int,
        start_character: int,
        end_line: int,
        end_character: int,
    ) -> tuple[int, int, int, int]:
        if isinstance(action, dict):
            edit = action.get("edit")
            if isinstance(edit, dict):
                for document_change in edit.get("documentChanges", []):
                    edits = document_change.get("edits", [])
                    candidates = edits if len(edits) > 1 else edits[:1]
                    for text_edit in candidates:
                        edit_range = text_edit.get("range", {})
                        start = edit_range.get("start", {})
                        end = edit_range.get("end", {})
                        if not (
                            {"line", "character"} <= start.keys()
                            and {"line", "character"} <= end.keys()
                        ):
                            continue
                        new_text = text_edit.get("newText")
                        if len(edits) > 1:
                            if not isinstance(new_text, str) or not parse_simp_facts(
                                new_text
                            ):
                                continue
                        return (
                            start["line"],
                            start["character"],
                            end["line"],
                            end["character"],
                        )
                for edits in (edit.get("changes") or {}).values():
                    if len(edits) != 1:
                        continue
                    text_edit = edits[0]
                    edit_range = text_edit.get("range", {})
                    start = edit_range.get("start", {})
                    end = edit_range.get("end", {})
                    if {"line", "character"} <= start.keys() and {
                        "line",
                        "character",
                    } <= end.keys():
                        return (
                            start["line"],
                            start["character"],
                            end["line"],
                            end["character"],
                        )
        return start_line, start_character, end_line, end_character

    def _get_minimal_hint(
        self,
        path: str,
        start_line: int,
        start_character: int,
        end_line: int,
        end_character: int,
        actions: list,
        options: HintOptions,
    ) -> HintResult:
        actions = list(actions or ())
        source = self.get_file_content(path)
        goal_result = self.get_goal(path, start_line, start_character)
        goal_text = ""
        if isinstance(goal_result, dict):
            goals = goal_result.get("goals") or []
            if goals:
                goal_text = str(goals[0])
            elif isinstance(goal_result.get("goal"), str):
                goal_text = goal_result["goal"]
        elif isinstance(goal_result, str):
            goal_text = goal_result
        elif isinstance(goal_result, list) and goal_result:
            goal_text = str(goal_result[0])

        suggestion_facts: list[str] = []
        suggestion_action: dict | None = None
        seen_suggestions: set[tuple[str, ...]] = set()
        for action in actions:
            facts = self._code_action_simp_facts(action)
            if not facts:
                continue
            key = tuple(facts)
            if key not in seen_suggestions:
                seen_suggestions.add(key)
                if suggestion_action is None:
                    suggestion_action = action
                    suggestion_facts = facts

        discovered_local: list[str] = []
        namespace = options.namespace
        if options.include_local_context:
            declarations, discovered_namespace = self._visible_declarations(
                source, start_line
            )
            discovered_local.extend(declarations)
            discovered_local.extend(extract_goal_hypotheses(goal_text))
            if namespace is None:
                namespace = discovered_namespace
        elif namespace is None:
            namespace = extract_current_namespace(source, start_line)

        local = list(
            dict.fromkeys(
                normalize_fact(name)
                for name in (*options.local_facts, *discovered_local)
                if normalize_fact(name)
            )
        )

        universe = set(suggestion_facts)
        if options.allowed_facts is not None:
            universe.update(options.allowed_facts)
        universe.update(local)

        target_range = self._suggestion_target_range(
            suggestion_action,
            start_line,
            start_character,
            end_line,
            end_character,
        )
        line_count = len(source.splitlines(keepends=True))
        if (
            target_range[0] < 0
            or target_range[2] >= line_count
            or target_range[0] > target_range[2]
        ):
            target_range = (start_line, start_character, end_line, end_character)
        original_suggestion = suggestion_facts or None

        def check(facts: list[str]) -> HintCheck:
            tactic = render_simp_hint(facts, options.tactic)
            updated = False
            try:
                trial = self._replace_document_range(source, *target_range, tactic)
                self.update_file_content(path, trial)
                updated = True
                report = self.get_diagnostics(
                    path,
                    start_line=target_range[0],
                    end_line=target_range[2],
                    inactivity_timeout=options.timeout,
                )
                diagnostics = getattr(report, "diagnostics", report)
                errors = [
                    str(item.get("message", ""))
                    for item in diagnostics
                    if item.get("severity") == 1
                ]
                timed_out = bool(getattr(report, "timed_out", False))
                success = getattr(report, "success", not errors)
                if timed_out:
                    errors.append("diagnostics timed out")
                closed = bool(success) and not timed_out and not errors
                if not closed and not errors:
                    errors.append("kernel rejected the candidate")
                return HintCheck(facts=facts, closed=closed, errors=errors)
            except Exception as exc:  # A failed trial is a rejected candidate.
                return HintCheck(facts=facts, closed=False, errors=[str(exc)])
            finally:
                if updated:
                    try:
                        self.update_file_content(path, source)
                    except Exception:
                        pass

        outcome = bounded_minimal_search(
            sorted(universe),
            check=check,
            budget=options.max_kernel_requests,
            complete_candidate=original_suggestion,
            dependencies=options.dependencies,
            excluded_facts=options.excluded_facts,
            allowed_facts=options.allowed_facts,
            namespace=namespace,
            local_facts=local,
            local_facts_always_allowed=options.local_facts_always_allowed,
            include_empty=options.include_empty,
        )
        hint = (
            render_simp_hint(outcome.facts, options.tactic)
            if outcome.facts is not None and outcome.closed
            else None
        )
        selected_action = suggestion_action if outcome.closed else None
        return HintResult(
            actions,
            status=outcome.status,
            hint=hint,
            facts=outcome.facts or [],
            optimal=outcome.optimal,
            kernel_requests=outcome.kernel_requests,
            budget=outcome.budget,
            exhausted=outcome.exhausted,
            attempts=outcome.attempts,
            reason=outcome.reason,
            excluded_facts=options.excluded_facts,
            allowed_facts=options.allowed_facts,
            local_facts=local,
            action=selected_action,
            verified=outcome.verified,
        )

    def get_minimal_hint(
        self,
        path: str,
        start_line: int,
        start_character: int,
        end_line: int,
        end_character: int,
        **kwargs,
    ) -> HintResult:
        """Return the shortest kernel-checked hint allowed by the caller."""

        kwargs.pop("return_hint", None)
        return self.get_code_actions(
            path,
            start_line,
            start_character,
            end_line,
            end_character,
            return_hint=True,
            **kwargs,
        )

    get_minimum_hint = get_minimal_hint
    find_minimal_hint = get_minimal_hint
    find_minimum_hint = get_minimal_hint
    find_min_hint = get_minimal_hint
    find_hint = get_minimal_hint
    minimum_hint = get_minimal_hint
    minimal_hint = get_minimal_hint
    shortest_hint = get_minimal_hint
    get_shortest_hint = get_minimal_hint
    get_hint = get_minimal_hint

    def get_code_action_resolve(self, code_action: dict) -> dict:
        """Resolve a code action.

        Calls the :guilabel:`codeAction/resolve` method.

        Use :meth:`get_code_actions` to get the code actions in a file first. Select one and get the resolved code action.
        Then apply the resolved code action using :meth:`apply_code_action_resolve`.

        More information:

        - LSP Docs: `Code Action Resolve Request <https://microsoft.github.io/language-server-protocol/specifications/lsp/3.17/specification/#codeAction_resolve>`_
        - Lean Source: `Basic.lean\u200b <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/CodeActions/Basic.lean#L145>`_

        Example response:

        .. code-block:: python

            {
                'title': 'Update #guard_msgs with tactic output',
                'kind': 'quickfix',
                'isPreferred': True,
                'edit': {
                    'documentChanges': [
                        {
                            'textDocument': {
                                'version': 0,
                                'uri': 'file:///home/ooo/Code/leanclient/.test_env/LeanTestProject/Basic.lean'
                            },
                            'edits': [
                                {
                                    'range': {
                                        'start': {'line': 12, 'character': 0},
                                        'end': {'line': 12, 'character': 15}
                                    },
                                    'newText': '/-- info: 1 -/\\n'
                                }
                            ]
                        }
                    ]
                }
            }


        Args:
            code_action (dict): Code action as returned by :meth:`get_code_actions` (only one).

        Returns:
            dict: Resolved code action.
        """
        try:
            uri = list(code_action["edit"]["changes"].keys())[0]
            with self._opened_files_lock:
                if uri not in self.opened_files:
                    self.open_file(uri)
        except Exception:
            pass

        try:
            result = self._send_request_sync("codeAction/resolve", code_action)
            return result
        except Exception as e:
            # Return error in the old format for backward compatibility
            if "LSP Error:" in str(e):
                error_msg = str(e).replace("LSP Error: ", "")
                import ast

                try:
                    error_dict = ast.literal_eval(error_msg)
                    return {"error": error_dict}
                except Exception:
                    return {"error": {"message": str(e)}}
            raise

    def apply_code_action_resolve(self, code_action_resolved: dict) -> None:
        """Apply all edits of a resolved code action.

        Helper to apply the edits required to resolve a code action.
        Converts the edits to :class:`DocumentContentChange` and calls :meth:`update_file`

        First get the code action using :meth:`get_code_actions`, then resolve it using :meth:`get_code_action_resolve`.
        Finally apply the resolved code action using this method.

        Note:
            Does not update the file system, only the in-memory representation of the file in the LSP.
            Use :meth:`get_file_content` to get the updated file content.

        Args:
            code_action_resolved (dict): Resolved code action as returned by :meth:`get_code_action_resolve`.
        """
        changes_per_uri = defaultdict(list)
        for document_change in code_action_resolved["edit"]["documentChanges"]:
            uri = document_change["textDocument"]["uri"]
            for edit in document_change["edits"]:
                changes_per_uri[uri].append(
                    DocumentContentChange(
                        text=edit["newText"],
                        start=[
                            edit["range"]["start"]["line"],
                            edit["range"]["start"]["character"],
                        ],
                        end=[
                            edit["range"]["end"]["line"],
                            edit["range"]["end"]["character"],
                        ],
                    )
                )

        for uri, changes in changes_per_uri.items():
            self.update_file(self._uri_to_local(uri), changes)

    def get_info_trees(self, path: str, parse: bool = False) -> list:
        """Get info trees for a all "method" symbols (e.g. theorems) in a file.

        Inserts ``#info_trees in`` for each method symbol and analyzes resulting diagnostic messages.

        Note:
            This method currently only returns info trees for symbols of kind "method" (e.g. "theorem").
            Further, this method ignores invalid symbols, e.g. if a theorem contains a syntax error.

        More information:
            - `Commit <https://github.com/leanprover/lean4/commit/de99c8015a547bcd8baa91852970a2e15cda2abf>`_

        Check :func:`leanclient.info_tree.parse_info_tree` for more information on the parsed info tree format.

        Example response:

        .. code-block:: python

           [
               '''• command @ ⟨18, 0⟩-⟨18, 52⟩ @ Lean.Elab.Command.elabDeclaration
              • Nat : Type @ ⟨18, 24⟩-⟨18, 27⟩ @ Lean.Elab.Term.elabIdent
                • [.] Nat : some Sort.{?_uniq.127} @ ⟨18, 24⟩-⟨18, 27⟩
                • Nat : Type @ ⟨18, 24⟩-⟨18, 27⟩
              • n (isBinder := true) : Nat @ ⟨18, 20⟩-⟨18, 21⟩
              • n + 0 = n : Prop @ ⟨18, 31⟩-⟨18, 40⟩ @ «_aux_Init_Notation___macroRules_term_=__2»
                • Macro expansion
                  n + 0 = n
                  ===>
                  binrel% Eq✝ (n + 0) n
                  • n + 0 = n : Prop @ ⟨18, 31⟩†-⟨18, 40⟩† @ Lean.Elab.Term.Op.elabBinRel
                    • n + 0 = n : Prop @ ⟨18, 31⟩†-⟨18, 40⟩†
                      • n + 0 : Nat @ ⟨18, 31⟩-⟨18, 36⟩ @ «_aux_Init_Notation___macroRules_term_+__2»
                        • Macro expansion
                          n + 0
                          ===>
                          binop% HAdd.hAdd✝ n 0
                          • n + 0 : Nat @ ⟨18, 31⟩†-⟨18, 36⟩†
                            • [.] Eq✝ : none @ ⟨18, 31⟩†-⟨18, 40⟩†
                            • [.] HAdd.hAdd✝ : none @ ⟨18, 31⟩†-⟨18, 36⟩†
                            • n : Nat @ ⟨18, 31⟩-⟨18, 32⟩ @ Lean.Elab.Term.elabIdent
                              • [.] n : none @ ⟨18, 31⟩-⟨18, 32⟩
                              • n : Nat @ ⟨18, 31⟩-⟨18, 32⟩
                            • 0 : Nat @ ⟨18, 35⟩-⟨18, 36⟩ @ Lean.Elab.Term.elabNumLit
                      • n : Nat @ ⟨18, 39⟩-⟨18, 40⟩ @ Lean.Elab.Term.elabIdent
                        • [.] n : none @ ⟨18, 39⟩-⟨18, 40⟩
                        • n : Nat @ ⟨18, 39⟩-⟨18, 40⟩
              • CustomInfo(Lean.Elab.Term.AsyncBodyInfo)
                • incomplete (isBinder := true) : ∀ (n : Nat), n + 0 = n @ ⟨18, 8⟩-⟨18, 18⟩
                • n (isBinder := true) : Nat @ ⟨18, 20⟩-⟨18, 21⟩
                • CustomInfo(Lean.Elab.Term.BodyInfo)
                  • Tactic @ ⟨18, 44⟩-⟨18, 52⟩
                    (Term.byTactic "by" (Tactic.tacticSeq (Tactic.tacticSeq1Indented [(Tactic.tacticSorry "sorry")])))
                    before
                    n : Nat
                    ⊢ n + 0 = n
                    after no goals
                    • Tactic @ ⟨18, 44⟩-⟨18, 46⟩
                      "by"
                      before
                      n : Nat
                      ⊢ n + 0 = n
                      after no goals
                      • Tactic @ ⟨18, 47⟩-⟨18, 52⟩ @ Lean.Elab.Tactic.evalTacticSeq
                        (Tactic.tacticSeq (Tactic.tacticSeq1Indented [(Tactic.tacticSorry "sorry")]))
                        before
                        n : Nat
                        ⊢ n + 0 = n
                        after no goals
                        • Tactic @ ⟨18, 47⟩-⟨18, 52⟩ @ Lean.Elab.Tactic.evalTacticSeq1Indented
                          (Tactic.tacticSeq1Indented [(Tactic.tacticSorry "sorry")])
                          before
                          n : Nat
                          ⊢ n + 0 = n
                          after no goals
                          • Tactic @ ⟨18, 47⟩-⟨18, 52⟩ @ Lean.Parser.Tactic._aux_Init_Tactics___macroRules_Lean_Parser_Tactic_tacticSorry_1
                            (Tactic.tacticSorry "sorry")
                            before
                            n : Nat
                            ⊢ n + 0 = n
                            after no goals
                            • Tactic @ ⟨18, 47⟩†-⟨18, 52⟩† @ Lean.Elab.Tactic.evalExact
                              (Tactic.exact "exact" (Term.sorry "sorry"))
                              before
                              n : Nat
                              ⊢ n + 0 = n
                              after no goals
                              • sorry : n + 0 = n @ ⟨18, 47⟩†-⟨18, 52⟩† @ Lean.Elab.Term.elabSorry
                • incomplete (isBinder := true) : ∀ (n : Nat), n + 0 = n @ ⟨18, 8⟩-⟨18, 18⟩'''

                ...
           ]

        Args:
            path (str): Relative file path.
            parse (bool): Whether to parse the info trees. Parsing is experimental! Defaults to False.

        Returns:
            list: List of info trees as raw strings or parsed into structured data if `parse` is True.
        """
        # Find the lines of all "method" symbols in the document (e.g. "theorem").
        # Lean's module system nests declarations under `section`/namespace
        # symbols, so recurse into children. get_document_symbols only maps
        # top-level kinds to strings; nested symbols keep the raw int (6 = method).
        symbols = self.get_document_symbols(path)

        def _method_lines(syms: list) -> list:
            found = []
            for s in syms:
                if s.get("kind") in ("method", 6):
                    found.append(s["range"]["start"]["line"])
                found.extend(_method_lines(s.get("children") or []))
            return found

        lines = _method_lines(symbols)

        if not lines:
            return []

        # Add new line before each symbol line `#info_trees in`
        changes = []
        info_trees_lines = []
        for i, line in enumerate(sorted(lines)):
            info_trees_lines.append(line + i)
            pos = [line + i, 0]
            changes.append(
                DocumentContentChange(text="#info_trees in\n", start=pos, end=pos)
            )
        self.update_file(path, changes)
        diagnostics = self.get_diagnostics(path)

        # Revert the changes to remove the added lines
        revert_changes = []
        for line in reversed(info_trees_lines):
            revert_changes.append(
                DocumentContentChange(text="", start=[line, 0], end=[line + 1, 0])
            )
        self.update_file(path, revert_changes)

        # Extract info trees from diagnostic messages
        info_trees = []
        for message in diagnostics:
            if message["severity"] == 3:
                line = message["range"]["start"]["line"]
                if line in info_trees_lines:
                    info_trees.append(message["message"])

        if parse:
            # Parse the info trees into structured data
            info_trees = [
                parse_info_tree(info_tree) for info_tree in info_trees if info_tree
            ]
        return info_trees

    def prepare_module_hierarchy(self, path: str) -> dict | None:
        """Prepare module hierarchy for a file.

        The :guilabel:`$/lean/prepareModuleHierarchy` method returns module information
        for a file, including its name and URI. This is the entry point for exploring
        the module hierarchy - call this first before getting imports.

        The file is automatically opened and processed to ensure import data is available.

        More information:

        - Lean Source: `Watchdog.lean\u200b\u200b\u200b\u200b\u200b\u200b\u200b <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/Watchdog.lean>`_

        Example response:

        .. code-block:: python

            {
                'name': 'Mathlib.Data.List.Basic',
                'uri': 'file:///path/.lake/packages/mathlib/...',
                'data': None
            }

        Args:
            path (str): Relative file path.

        Returns:
            dict | None: Module info or None.
        """
        path = self._normalize_local_path(path)

        # Ensure file is opened and processed so imports are available
        self.get_diagnostics(path)

        with self._opened_files_lock:
            uri = self.opened_files[path].uri

        params = {"textDocument": {"uri": uri}}
        return self._send_request_sync("$/lean/prepareModuleHierarchy", params)

    def get_module_imports(self, module: dict) -> list[dict]:
        """Get all imports of a module.

        The :guilabel:`$/lean/moduleHierarchy/imports` method returns all modules
        imported by the given module (its dependencies).

        More information:

        - Lean Source: `Watchdog.lean\u200b\u200b\u200b\u200b\u200b\u200b <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/Watchdog.lean>`_

        Example response:

        .. code-block:: python

            [
                {
                    'module': {'name': 'Mathlib', 'uri': 'file://...'},
                    'kind': {
                        'isPrivate': False,
                        'isAll': False,
                        'metaKind': 'nonMeta'
                    }
                }
            ]

        Note:
            Returns empty list when import data unavailable.
            Use :meth:`prepare_module_hierarchy` first to ensure file is processed.

        Args:
            module (dict): Module dict from prepare_module_hierarchy().

        Returns:
            list[dict]: List of imports.
        """
        params = {"module": module}
        result = self._send_request_sync("$/lean/moduleHierarchy/imports", params)
        return result if result is not None else []

    def get_module_imported_by(self, module: dict) -> list[dict]:
        """Get all modules that import this module (reverse dependencies).

        The :guilabel:`$/lean/moduleHierarchy/importedBy` method returns all modules
        that import the given module.

        More information:

        - Lean Source: `Watchdog.lean\u200b\u200b\u200b\u200b\u200b <https://github.com/leanprover/lean4/blob/master/src/Lean/Server/Watchdog.lean>`_

        Example response format is the same as get_module_imports().

        Note:
            Returns empty list when import data unavailable.
            Use :meth:`prepare_module_hierarchy` first to ensure file is processed.

        Args:
            module (dict): Module dict from prepare_module_hierarchy().

        Returns:
            list[dict]: List of imports in same format as get_module_imports().

        """
        params = {"module": module}
        result = self._send_request_sync("$/lean/moduleHierarchy/importedBy", params)
        return result if result is not None else []

    @experimental
    def get_widgets(self, path: str, line: int, character: int) -> list[dict]:
        """Get panel widgets at a file position.

        Panel widgets are interactive UI elements displayed in the Lean infoview,
        such as proof state visualizations, #png images, or custom widgets.

        This uses the Lean RPC method ``Lean.Widget.getWidgets``.

        Example response:

        .. code-block:: python

            [
                {
                    'id': 'widget-123',
                    'javascriptHash': 'abc123...',
                    'range': {'start': {'line': 5, 'character': 0}, ...},
                    'name?': 'ProofWidgets.HtmlDisplay',
                    'props': {'html': {...}}  # Widget-specific data
                }
            ]

        Args:
            path (str): Relative file path.
            line (int): Line number (0-indexed).
            character (int): Character number (0-indexed).

        Returns:
            list[dict]: List of widget instances at the position.
        """
        self.open_file(path)
        uri = self._local_to_uri(path)
        result = self._rpc_call(
            uri,
            "Lean.Widget.getWidgets",
            {"line": line, "character": character},
            line=line,
            character=character,
        )
        return result.get("widgets", [])

    @experimental
    def get_interactive_diagnostics(
        self,
        path: str,
        start_line: int | None = None,
        end_line: int | None = None,
        extract_widgets: bool = False,
    ) -> list[dict]:
        """Get interactive diagnostics with embedded widget data.

        Interactive diagnostics include widgets embedded in diagnostic messages,
        such as images from ``#png`` or custom error visualizations.

        This uses the Lean RPC method ``Lean.Widget.getInteractiveDiagnostics``.

        Args:
            path (str): Relative file path.
            start_line (int | None): Start line (0-indexed). If None, gets all diagnostics.
            end_line (int | None): End line (0-indexed, exclusive). If None, gets all diagnostics.
            extract_widgets (bool): If True, extract and return widget instances from
                the diagnostics instead of the full diagnostic objects. Defaults to False.

        Returns:
            list[dict]: List of interactive diagnostic objects, or list of widget
                instance dictionaries if extract_widgets is True.
        """
        self.open_file(path)
        uri = self._local_to_uri(path)

        params: dict[str, Any] = {}
        if start_line is not None and end_line is not None:
            params["lineRange"] = {"start": start_line, "end": end_line}

        result = self._rpc_call(
            uri, "Lean.Widget.getInteractiveDiagnostics", params, line=0, character=0
        )
        diagnostics = result if isinstance(result, list) else []

        if not extract_widgets:
            return diagnostics

        return [
            widget
            for diag in diagnostics
            for widget in extract_widgets_from_interactive_diag(diag)
        ]

    @experimental
    def get_widget_source(
        self, path: str, line: int, character: int, widget: dict
    ) -> dict:
        """Get the source code/data for rendering a widget.

        This retrieves the JavaScript module hash and props needed to render
        a widget instance. The widget parameter should be a widget instance
        returned from ``get_widgets`` or ``get_interactive_diagnostics``.

        This uses the Lean RPC method ``Lean.Widget.getWidgetSource``.

        Args:
            path (str): Relative file path.
            line (int): Line number (0-indexed).
            character (int): Character number (0-indexed).
            widget (dict): Widget instance with at least 'id' and 'javascriptHash' fields.

        Returns:
            dict: Widget source information including JavaScript module data.
        """
        self.open_file(path)
        uri = self._local_to_uri(path)

        # The widget needs its hash and optional props
        params = {
            "pos": {"line": line, "character": character},
            "hash": widget.get("javascriptHash", ""),
        }

        return self._rpc_call(
            uri,
            "Lean.Widget.getWidgetSource",
            params,
            line=line,
            character=character,
        )
