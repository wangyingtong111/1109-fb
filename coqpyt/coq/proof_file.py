import os
import hashlib
import json
import logging
import re
import tempfile
import shutil
import pickle
import uuid
from functools import lru_cache
from typing import Optional, Tuple, Union, List, Dict

from coqpyt.lsp.structs import (
    TextDocumentItem,
    TextDocumentIdentifier,
    VersionedTextDocumentIdentifier,
    TextDocumentContentChangeEvent,
    ResponseError,
    ErrorCodes,
)
from coqpyt.coq.lsp.structs import Result, Query, Range, GoalAnswer, Position
from coqpyt.coq.lsp.client import CoqLspClient
from coqpyt.coq.structs import TermType, Step, Term, ProofStep, ProofTerm
from coqpyt.coq.exceptions import *
from coqpyt.coq.changes import *
from coqpyt.coq.context import FileContext
from coqpyt.coq.base_file import CoqFile


class _AuxFile(object):
    CACHE_NAME = "coqpyt_cache"

    def __init__(
        self,
        file_path,
        coq_lsp_options: Tuple[str],
        copy: bool = False,
        workspace: Optional[str] = None,
        timeout: int = 30,
    ):
        self.__copy = copy
        self.__init_path(file_path)
        if workspace is not None:
            uri = f"file://{workspace}"
        else:
            uri = f"file://{self.path}"
        self.coq_lsp_client = CoqLspClient(
            uri, coq_lsp_options=coq_lsp_options, timeout=timeout
        )

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()

    def __init_path(self, file_path):
        new_path = os.path.join(
            os.path.dirname(file_path),
            "coqpyt_aux_" + str(uuid.uuid4()).replace("-", "") + ".v",
        )
        with open(new_path, "w"):
            # Create empty file
            pass

        if self.__copy:
            shutil.copyfile(file_path, new_path)

        self.path = new_path
        self.version = 1

    @staticmethod
    def _canonical_path(path: str, anchor: Optional[str] = None) -> str:
        """Resolves a path against an explicit project root, not the process cwd."""
        path = os.fspath(path)
        if anchor is not None:
            anchor = os.fspath(anchor)
        if path.startswith("file://"):
            path = path[len("file://") :]
        if not os.path.isabs(path):
            resolved = os.path.join(anchor, path) if anchor is not None else path
            # A caller may pass a path relative to the process cwd even when
            # also supplying a workspace.  Prefer the workspace-relative
            # interpretation, but fall back to the cwd-relative one if that is
            # the only path that exists.
            if (
                anchor is not None
                and not os.path.exists(resolved)
                and os.path.exists(os.path.abspath(path))
            ):
                resolved = os.path.abspath(path)
            path = resolved
        return os.path.realpath(os.path.abspath(path))

    @staticmethod
    def _loadpath_roots(coq_lsp_options: Optional[Tuple[str]]) -> List[str]:
        if not coq_lsp_options:
            return []

        options = list(coq_lsp_options)
        roots = []
        i = 0
        while i < len(options):
            option = options[i]
            if option in ["-R", "-Q"] and i + 1 < len(options):
                roots.append(_AuxFile._canonical_path(options[i + 1]))
                i += 3
            else:
                i += 1
        return roots

    @staticmethod
    def _effective_project_root(
        workspace: Optional[str],
        library_file: str,
        coq_lsp_options: Optional[Tuple[str]] = None,
    ) -> Tuple[str, bool]:
        """Returns the project root that owns *library_file*.

        The second element tells whether the root came from an explicit
        workspace/loadpath rather than from a fallback (the directory of a
        file in an installed library).
        """
        explicit_root = None
        loadpath_roots = _AuxFile._loadpath_roots(coq_lsp_options)
        if workspace is not None:
            root = _AuxFile._canonical_path(workspace)
            if not os.path.isdir(root):
                root = os.path.dirname(root)
            explicit_root = root
            file_abs = _AuxFile._canonical_path(library_file, root)
        else:
            roots = loadpath_roots
            anchor = roots[0] if roots and not os.path.isabs(library_file) else None
            file_abs = _AuxFile._canonical_path(library_file, anchor)

        # Use the most specific explicit root that actually contains the
        # library.  This separates sibling projects even if the caller passed
        # their common parent as the workspace.
        for root in loadpath_roots:
            try:
                contains_file = (
                    os.path.commonpath(
                        [os.path.normcase(root), os.path.normcase(file_abs)]
                    )
                    == os.path.normcase(root)
                )
            except ValueError:
                contains_file = False
            if contains_file:
                if explicit_root is None or len(root) > len(explicit_root):
                    explicit_root = root

        # Prefer the closest _CoqProject directory.  This keeps two sibling
        # projects isolated even when the caller passes their common parent as
        # the workspace.
        search_root = explicit_root or os.path.dirname(file_abs)
        current = os.path.dirname(file_abs)
        project_root = search_root
        while True:
            if os.path.isfile(os.path.join(current, "_CoqProject")) or os.path.isfile(
                os.path.join(current, "_RocqProject")
            ):
                project_root = current
                break
            if os.path.normcase(current) == os.path.normcase(search_root):
                break
            parent = os.path.dirname(current)
            if parent == current:
                break
            current = parent

        if explicit_root is None:
            project_root = os.path.dirname(file_abs)
            return project_root, False
        return project_root, True

    @staticmethod
    def _hash_file(path: str) -> str:
        digest = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _project_loadpaths(
        project_root: str, coq_lsp_options: Optional[Tuple[str]]
    ) -> List[Tuple[str, str]]:
        """Returns ``(physical_root, logical_prefix)`` loadpath mappings."""
        project_root_abs = os.path.realpath(project_root)

        def relevant(root):
            try:
                common = os.path.commonpath(
                    [
                        os.path.normcase(os.path.realpath(root)),
                        os.path.normcase(project_root_abs),
                    ]
                )
            except ValueError:
                return False
            return common in {
                os.path.normcase(os.path.realpath(root)),
                os.path.normcase(project_root_abs),
            }

        mappings = []
        options = list(coq_lsp_options or [])
        i = 0
        while i < len(options):
            option = options[i]
            if option in ["-R", "-Q"] and i + 2 < len(options):
                root = _AuxFile._canonical_path(options[i + 1], project_root)
                if relevant(root):
                    mappings.append(
                        (
                            root,
                            options[i + 2],
                        )
                    )
                i += 3
            else:
                i += 1

        for filename in ["_CoqProject", "_RocqProject"]:
            project_file = os.path.join(project_root, filename)
            if not os.path.isfile(project_file):
                continue
            with open(project_file, "r", encoding="utf-8", errors="replace") as f:
                tokens = f.read().split()
            i = 0
            while i < len(tokens):
                token = tokens[i]
                if token in ["-R", "-Q"] and i + 2 < len(tokens):
                    root = _AuxFile._canonical_path(tokens[i + 1], project_root)
                    if relevant(root):
                        mappings.append(
                            (
                                root,
                                tokens[i + 2],
                            )
                        )
                    i += 3
                else:
                    i += 1
        return mappings

    @staticmethod
    def _source_imports(text: str) -> List[Tuple[str, Optional[str]]]:
        """Extracts local ``Require`` names from Coq source.

        The result contains ``(logical_name, from_prefix)`` pairs.  The
        ``from_prefix`` is used by ``From X Require Y`` statements.
        """
        imports = []
        pattern = re.compile(
            r"(?:^\s*From\s+([^\s]+)\s+)?"
            r"Require\s+(?:Import\s+|Export\s+)?([^\n]+)",
            re.MULTILINE,
        )
        for match in pattern.finditer(text):
            from_prefix, names = match.group(1), match.group(2)
            names = re.sub(r"\(\*.*?\*\)", "", names).strip()
            for name in names.split():
                if name in ["Import", "Export"]:
                    continue
                terminated = name.endswith(".")
                name = name.rstrip(".")
                if name:
                    imports.append((name, from_prefix))
                if terminated:
                    break
        return imports

    @staticmethod
    def _resolve_import(
        logical_name: str,
        from_prefix: Optional[str],
        mappings: List[Tuple[str, str]],
    ) -> Optional[str]:
        if from_prefix is not None:
            logical_name = from_prefix + "." + logical_name

        candidates = []
        for root, prefix in mappings:
            if prefix in ["", logical_name] or logical_name.startswith(prefix + "."):
                remainder = logical_name[len(prefix) :].lstrip(".")
            elif not prefix:
                remainder = logical_name
            else:
                continue
            if remainder:
                candidates.append(
                    os.path.join(root, *remainder.split(".")) + ".v"
                )
        for candidate in candidates:
            if os.path.isfile(candidate):
                return os.path.realpath(candidate)

        # If the loadpath prefix is not declared in _CoqProject/options, Coq
        # may still resolve a logical suffix relative to one of the known
        # roots (as coq_makefile does).  Only use this as a fallback so it
        # cannot override an explicit mapping.
        for root, _ in mappings:
            for i in range(1, len(logical_name.split("."))):
                candidate = (
                    os.path.join(root, *logical_name.split(".")[i:]) + ".v"
                )
                if os.path.isfile(candidate):
                    return os.path.realpath(candidate)
        return None

    @staticmethod
    def _dependency_fingerprint(
        project_root: str,
        library_file: str,
        coq_lsp_options: Optional[Tuple[str]] = None,
    ) -> str:
        """Hashes a library and its project-local transitive dependencies.

        Installed libraries and unrelated files in the workspace are not
        walked.  Editing a main proof file therefore does not evict an
        unchanged helper library, while changing the helper (or one of its
        local imports) does.
        """
        root = os.path.normcase(os.path.realpath(project_root))
        file_abs = os.path.normcase(os.path.realpath(library_file))
        try:
            if os.path.commonpath([root, file_abs]) != root:
                return ""
        except ValueError:
            return ""
        if not os.path.isdir(root):
            return ""

        mappings = _AuxFile._project_loadpaths(project_root, coq_lsp_options)
        if not mappings:
            mappings = [(os.path.realpath(project_root), "")]

        visited = set()
        digest = hashlib.sha256()
        stack = [os.path.realpath(library_file)]
        while stack:
            path = stack.pop()
            if path in visited:
                continue
            visited.add(path)
            if not os.path.isfile(path):
                continue
            source_digest = _AuxFile._hash_file(path)
            digest.update(os.path.relpath(path, project_root).encode("utf-8"))
            digest.update(b"\0")
            digest.update(source_digest.encode("ascii"))
            digest.update(b"\0")

            vo_path = os.path.splitext(path)[0] + ".vo"
            if os.path.isfile(vo_path):
                digest.update(b".vo\0")
                digest.update(_AuxFile._hash_file(vo_path).encode("ascii"))
                digest.update(b"\0")

            if not path.endswith(".v"):
                continue
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                source = f.read()
            for logical_name, from_prefix in _AuxFile._source_imports(source):
                dependency = _AuxFile._resolve_import(
                    logical_name, from_prefix, mappings
                )
                if dependency is None:
                    continue
                dependency_norm = os.path.normcase(dependency)
                try:
                    if os.path.commonpath([root, dependency_norm]) != root:
                        continue
                except ValueError:
                    continue
                stack.append(dependency)

        for filename in ["_CoqProject", "_RocqProject"]:
            project_file = os.path.join(project_root, filename)
            if os.path.isfile(project_file):
                digest.update(filename.encode("utf-8"))
                digest.update(b"\0")
                digest.update(_AuxFile._hash_file(project_file).encode("ascii"))
                digest.update(b"\0")
        return digest.hexdigest()

    @staticmethod
    def get_library_identity(
        library_name: str,
        library_file: str,
        coq_lsp_options: Optional[Tuple[str]] = None,
        workspace: Optional[str] = None,
    ) -> Tuple[str, str, str]:
        """Returns ``(source_path, project_root, identity_hash)``.

        The identity includes the physical project root, the exact source, the
        loadpath options and a fingerprint of project-local dependencies.  A
        logical library name alone is never enough to reuse cached terms.
        """
        project_root, explicit_root = _AuxFile._effective_project_root(
            workspace, library_file, coq_lsp_options
        )
        file_abs = _AuxFile._canonical_path(library_file, project_root)
        dependency_hash = (
            _AuxFile._dependency_fingerprint(
                project_root, file_abs, coq_lsp_options=coq_lsp_options
            )
            if explicit_root
            else ""
        )
        object_file = os.path.splitext(file_abs)[0] + ".vo"
        object_hash = (
            _AuxFile._hash_file(object_file)
            if os.path.isfile(object_file)
            else ""
        )
        payload = {
            "library_name": library_name,
            "library_file": file_abs,
            "project_root": os.path.realpath(project_root),
            "coq_lsp_options": list(coq_lsp_options) if coq_lsp_options else [],
            "source_hash": _AuxFile._hash_file(file_abs),
            "object_hash": object_hash,
            "dependency_hash": dependency_hash,
        }
        identity = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(
                "utf-8"
            )
        ).hexdigest()
        return file_abs, project_root, identity

    def _handle_exception(self, e):
        if not isinstance(e, ResponseError) or e.code not in [
            ErrorCodes.ServerQuit.value,
            ErrorCodes.ServerTimeout.value,
        ]:
            self.coq_lsp_client.shutdown()
            self.coq_lsp_client.exit()
        os.remove(self.path)

    def __get_queries(self, keyword):
        uri = f"file://{self.path}"
        if uri not in self.coq_lsp_client.lsp_endpoint.diagnostics:
            return []

        searches = {}
        lines = self.read().split("\n")
        for diagnostic in self.coq_lsp_client.lsp_endpoint.diagnostics[uri]:
            command = lines[diagnostic.range.start.line : diagnostic.range.end.line + 1]
            if len(command) == 0:
                continue
            elif len(command) == 1:
                command[0] = command[0][
                    diagnostic.range.start.character : diagnostic.range.end.character
                    + 1
                ]
            else:
                command[0] = command[0][diagnostic.range.start.character :]
                command[-1] = command[-1][: diagnostic.range.end.character + 1]
            command = "".join(command).strip()

            if command.startswith(keyword):
                query = command[len(keyword) + 1 : -1]
                if query not in searches:
                    searches[query] = []
                searches[query].append(Result(diagnostic.range, diagnostic.message))

        res = []
        for query, results in searches.items():
            res.append(Query(query, results))

        return res

    def get_diagnostics(self, keyword, search, line):
        for query in self.__get_queries(keyword):
            if query.query == f"{search}":
                for result in query.results:
                    if result.range.start.line == line:
                        return result.message
                break
        return None

    def read(self):
        with open(self.path, "r") as f:
            return f.read()

    def write(self, text):
        with open(self.path, "w") as f:
            f.write(text)

    def append(self, text):
        with open(self.path, "a") as f:
            f.write(text)

    def truncate(self, text):
        text = text.encode("utf-8")
        with open(self.path, "rb+") as f:
            # We find the last occurrence of text and truncate everything after it
            file_content = f.read()
            f.seek(-(len(file_content) - file_content.rfind(text)), os.SEEK_END)
            f.truncate()

    def didOpen(self):
        uri = f"file://{self.path}"
        try:
            self.coq_lsp_client.didOpen(TextDocumentItem(uri, "coq", 1, self.read()))
        except Exception as e:
            self._handle_exception(e)
            raise e

    def didChange(self):
        uri = f"file://{self.path}"
        self.version += 1
        try:
            self.coq_lsp_client.didChange(
                VersionedTextDocumentIdentifier(uri, self.version),
                [TextDocumentContentChangeEvent(None, None, self.read())],
            )
        except Exception as e:
            self._handle_exception(e)
            raise e

    def close(self):
        self.coq_lsp_client.shutdown()
        self.coq_lsp_client.exit()
        os.remove(self.path)

    @staticmethod
    @lru_cache(maxsize=128)
    def __load_library(
        library_name: str,
        library_file: str,
        library_hash: str,
        timeout: int,
        coq_lsp_options: Tuple[str] = None,
        workspace: Optional[str] = None,
    ):
        # NOTE: the library_hash attribute is only used for the LRU cache
        coq_file = CoqFile(
            library_file,
            workspace=workspace,
            coq_lsp_options=coq_lsp_options,
            library=library_name,
            timeout=timeout,
        )
        try:
            coq_file.run()
            if not coq_file.is_valid:
                raise InvalidFileException(library_file)
            return coq_file.context
        finally:
            coq_file.close()

    @staticmethod
    def set_cache_size(size: Optional[int]):
        _AuxFile._AuxFile__load_library = lru_cache(maxsize=size)(
            _AuxFile.__load_library.__wrapped__,
        )

    @classmethod
    def get_coqpyt_disk_cache_loc(cls) -> Optional[str]:
        if "HOME" in os.environ:
            home_dir = os.environ["HOME"]
        elif "USERPROFILE" in os.environ:
            home_dir = os.environ["USERPROFILE"]
        else:
            return None
        cache_loc = os.path.join(home_dir, ".cache", cls.CACHE_NAME)
        return cache_loc

    @classmethod
    def get_from_disk_cache(cls, library_hash: str) -> Optional[Dict[str, Term]]:
        coqpyt_cache_loc = cls.get_coqpyt_disk_cache_loc()
        if coqpyt_cache_loc is None:
            return None
        library_cache_loc = os.path.join(coqpyt_cache_loc, library_hash)
        if os.path.exists(library_cache_loc):
            with open(library_cache_loc, "rb") as f:
                return pickle.load(f)

    @classmethod
    def to_disk_cache(cls, library_hash: str, terms: Dict[str, Term]):
        coqpyt_cache_loc = cls.get_coqpyt_disk_cache_loc()
        if coqpyt_cache_loc is None:
            return
        library_cache_loc = os.path.join(coqpyt_cache_loc, library_hash)
        os.makedirs(coqpyt_cache_loc, exist_ok=True)
        with open(library_cache_loc, "wb") as f:
            pickle.dump(terms, f)

    @classmethod
    def get_library(
        cls,
        library_name: str,
        library_file: str,
        timeout: int,
        coq_lsp_options: Tuple[str],
        workspace: Optional[str] = None,
        use_disk_cache: bool = False,
        library_hash: Optional[str] = None,
    ) -> Dict[str, Term]:
        library_file, project_root, identity = cls.get_library_identity(
            library_name,
            library_file,
            coq_lsp_options=coq_lsp_options,
            workspace=workspace,
        )
        if library_hash is None:
            library_hash = identity
        if use_disk_cache:
            cached_library = cls.get_from_disk_cache(library_hash)
            if cached_library is not None:
                return cached_library
        aux_context = _AuxFile.__load_library(
            library_name,
            library_file,
            library_hash,
            timeout,
            coq_lsp_options,
            workspace=project_root,
        )
        # FIXME: we ignore the usage of "Local" from imported files to
        # simplify the implementation. However, they can be used:
        # https://coq.inria.fr/refman/language/core/modules.html?highlight=local#coq:attr.local
        # NOTE: We handle "Local" separately from section-local keywords
        # due to the aforementioned reason. The handling should be different
        # for both types of keywords.
        terms = aux_context.terms
        for term in aux_context.terms.keys():
            if terms[term].text.startswith("Local"):
                terms.pop(term)
        if use_disk_cache:
            cls.to_disk_cache(library_hash, terms)
        return terms

    @staticmethod
    def get_libraries(aux_file: "_AuxFile") -> List[str]:
        aux_file.append("\nPrint Libraries.")
        aux_file.didChange()

        last_line = len(aux_file.read().split("\n")) - 1
        libraries = aux_file.get_diagnostics("Print Libraries", "", last_line)
        aux_file.truncate("\nPrint Libraries.")
        return list(map(lambda line: line.strip(), libraries.split("\n")[1:-1]))

    @staticmethod
    def _parse_located_library(message: str) -> str:
        """Extracts the source path from a ``Locate Library`` response."""
        lines = [line.strip() for line in message.splitlines() if line.strip()]
        if not lines:
            raise RuntimeError("Empty Locate Library response")
        path = lines[-1].strip("\"'")
        if path.endswith(".vo"):
            return path[:-1]
        if path.endswith(".v"):
            return path
        # Older coq-lsp versions append a full stop to the path.
        if path.endswith(".vo."):
            return path[:-2]
        token = path.split()[-1]
        return token[:-1] if token.endswith(".") else token

    @staticmethod
    def get_coq_context(
        timeout: int,
        workspace: Optional[str] = None,
        use_disk_cache: bool = False,
        coq_lsp_options: Tuple[str] = None,
    ) -> FileContext:
        temp_path = os.path.join(
            tempfile.gettempdir(), "aux_" + str(uuid.uuid4()).replace("-", "") + ".v"
        )

        with _AuxFile(
            file_path=temp_path,
            coq_lsp_options=coq_lsp_options,
            timeout=timeout,
            workspace=workspace,
        ) as aux_file:
            aux_file.didOpen()
            libraries = _AuxFile.get_libraries(aux_file)
            for library in libraries:
                aux_file.append(f"\nLocate Library {library}.")
            aux_file.didChange()

            context = FileContext(temp_path)
            for i, library in enumerate(libraries):
                v_file = _AuxFile._parse_located_library(
                    aux_file.get_diagnostics("Locate Library", library, i + 1)
                )
                library_file, _, identity = _AuxFile.get_library_identity(
                    library,
                    v_file,
                    coq_lsp_options=coq_lsp_options,
                    workspace=workspace,
                )
                terms = _AuxFile.get_library(
                    library,
                    library_file,
                    timeout,
                    workspace=workspace,
                    use_disk_cache=use_disk_cache,
                    coq_lsp_options=coq_lsp_options,
                    library_hash=identity,
                )
                context.add_library(
                    library, terms, identity=identity, source=library_file
                )

        return context


class ProofFile(CoqFile):
    """Allows to get information about the proofs of a Coq file.
    ProofState will run the file from its current state, i.e., if the file
    has finished its execution, ProofState won't return anything. The Coq file
    will be fully checked after the creation of a ProofState.
    """

    def __init__(
        self,
        file_path: str,
        library: Optional[str] = None,
        timeout: int = 30,
        memory_limit: int = 2097152,
        workspace: Optional[str] = None,
        coq_lsp: str = "coq-lsp",
        coq_lsp_options: Tuple[str] = None,
        coqtop: str = "coqtop",
        error_mode: str = "strict",
        use_disk_cache: bool = False,
    ):
        """Creates a ProofFile.

        Args:
            file_path (str): Path of the Coq file.
            library (Optional[str], optional): The library of the file. Defaults to None.
            timeout (int, optional): Timeout used in coq-lsp. Defaults to 30.
            memory_limit (int, optional): RAM limit for the coq-lsp process
                in kbytes. It only works for Linux systems. Defaults to 2097152.
            workspace (Optional[str], optional): Absolute path for the workspace.
                If the workspace is not defined, the workspace is equal to the
                path of the file.
            coq_lsp (str, optional): Path to the coq-lsp binary. Defaults to "coq-lsp".
            coqtop (str, optional): Path to the coqtop binary used to compile the Coq libraries
                imported by coq-lsp. This is NOT passed as a parameter to coq-lsp, it is
                simply used to check the Coq version in use. Defaults to "coqtop".
            error_mode (str, optional): How errors are handled. Can be "strict" or "warning".
                If "strict", an exception will be raised when an unexpected behavior occurs.
                If "warning", a warning will be logged instead (it only applies to recoverable errors).
                Defaults to "strict".
            use_disk_cache (bool, optional): If True, the terms from each loaded library are stored
                in a cache on disk. Then, when creating or manipulating future proof files, terms are
                loaded from the cache if the library has the same project root, loadpath, source
                and project-local dependency fingerprint. Note that if the Coq version changes,
                or the version of coqpyt changes, the cache should be deleted.
        """
        if not os.path.isabs(file_path):
            file_path = os.path.abspath(file_path)
        super().__init__(
            file_path,
            library=library,
            timeout=timeout,
            memory_limit=memory_limit,
            workspace=workspace,
            coq_lsp=coq_lsp,
            coqtop=coqtop,
            coq_lsp_options=coq_lsp_options,
        )
        workspace_root = self.workspace if self.workspace is not None else self.path
        workspace_root = _AuxFile._canonical_path(workspace_root)
        if not os.path.isdir(workspace_root):
            workspace_root = os.path.dirname(workspace_root)
        self.__workspace_root = workspace_root
        self.__aux_file = _AuxFile(
            file_path,
            timeout=self.timeout,
            coq_lsp_options=coq_lsp_options,
            workspace=self.__workspace_root,
        )
        self.__error_mode = error_mode
        self.__use_disk_cache = use_disk_cache
        self.__aux_file.didOpen()
        self.__coq_lsp_options = coq_lsp_options

        try:
            # We need to update the context already defined in the CoqFile
            self.context.update(
                _AuxFile.get_coq_context(
                    self.timeout,
                    workspace=self.__workspace_root,
                    coq_lsp_options=coq_lsp_options,
                    use_disk_cache=self.__use_disk_cache,
                )
            )
        except Exception as e:
            self.close()
            raise e

        self.__program_context: Dict[str, Tuple[Term, List[Term]]] = {}
        self.__proofs: List[ProofTerm] = []
        self.__open_proofs: List[ProofTerm] = []
        self.__last_end_pos: Optional[Position] = None
        self.__current_goals = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()

    def _handle_exception(self, e):
        try:
            super()._handle_exception(e)
        except Exception as e:
            self.__aux_file.close()
            raise e

    def __locate(self, search, line):
        located = self.__aux_file.get_diagnostics("Locate", f'"{search}"', line)
        trim = lambda x: x[:-25] if x.endswith("(default interpretation)") else x
        return list(map(trim, located.split("\n")))

    def __step_context(self, step: Step) -> List[Term]:
        stack, res = self.context.expr(step)[:0:-1], []
        while len(stack) > 0:
            el = stack.pop()
            if FileContext.is_id(el):
                term = self.context.get_term(FileContext.get_id(el))
                if term is not None and term not in res:
                    res.append(term)
            elif FileContext.is_notation(el):
                stack.append(el[1:])

                notation_name = el[2][1]
                line = len(self.__aux_file.read().split("\n"))
                self.__aux_file.append(f'\nLocate "{notation_name}".')
                self.__aux_file.didChange()
                notations = self.__locate(notation_name, line)
                if len(notations) == 1 and notations[0] == "Unknown notation":
                    continue

                for notation in notations:
                    scope = FileContext.get_notation_scope(notation)
                    try:
                        term = self.context.get_notation(notation_name, scope)
                        if term not in res:
                            res.append(term)
                        break
                    except NotationNotFoundException:
                        continue
                else:
                    e = NotationNotFoundException(notation_name)
                    if self.__error_mode == "strict":
                        raise e
                    else:
                        logging.warning(str(e))
            elif isinstance(el, list):
                for v in reversed(el):
                    if isinstance(v, (dict, list)):
                        stack.append(v)
            elif isinstance(el, dict):
                for v in reversed(el.values()):
                    if isinstance(v, (dict, list)):
                        stack.append(v)
        return res

    def __get_program_context(self) -> Tuple[Term, List[Term]]:
        expr = self.context.expr(self.prev_step)
        tag = self.context.ext_index(expr[1])
        if self.context.obligation_tag_with_id(tag):
            stack = expr[:0:-1]
            while len(stack) > 0:
                el = stack.pop()
                if not isinstance(el, list):
                    continue

                ident = FileContext.get_ident(el)
                if ident is not None:
                    # This works because the obligation must be in the
                    # same module as the program
                    id = self.context.append_module_prefix(ident)
                    return self.__program_context[id]

                for v in reversed(el):
                    if isinstance(v, list):
                        stack.append(v)
        else:
            id = self.current_goals.program[0][0][1]
            # This works because the obligation must be in the
            # same module as the program
            id = self.context.append_module_prefix(id)
            return self.__program_context[id]
        text = self.context.last_term.text
        raise RuntimeError(f"Unknown obligation command with tag number {tag}: {text}")

    def __handle_obligations(
        self,
        step: Step,
        undo: bool = False,
    ) -> bool:
        if not undo:
            for program in self.__goals(step.ast.range.end).program:
                id = self.context.append_module_prefix(program[0][1])
                # The new program is not recorded in the context yet
                if id not in self.__program_context:
                    context = self.__step_context(self.prev_step)
                    self.__program_context[id] = (self.context.last_term, context)
        elif len(self.__program_context) > 0:
            # Dicts are ordered in Python 3.7+, so we simply remove the last added program
            last_added = list(self.__program_context.keys())[-1]
            del self.__program_context[last_added]

    def __has_obligations(self, step: Step):
        for attr in self.context.attrs(step):
            # Program commands must have this attribute
            if attr["v"][0] == "program":
                # FIXME: We assume that Program commands are not defined in proofs
                # Program Definition introduces obligations, while Program Lemma
                # enters proof mode directly, so this is how we differentiate both
                # kinds of Program commands
                goals = self.__goals(step.ast.range.end)
                return not self.__in_proof(goals)
        else:
            return False

    def __handle_end_proof(
        self,
        step: Step,
        index: Optional[int] = None,
        open_index: Optional[int] = None,
        undo: bool = False,
    ):
        if undo:
            index = -1 if index is None else index
            open_index = len(self.__open_proofs) if open_index is None else open_index
            proof = self.__proofs.pop(index)
            proof.steps.pop()
            self.__open_proofs.insert(open_index, proof)
        else:
            index = len(self.__proofs) if index is None else index
            open_index = -1 if open_index is None else open_index
            open_proof = self.__open_proofs.pop(open_index)
            # The goals will be loaded if used (Lazy Loading)
            open_proof.steps.append(ProofStep(step, self.__goals, []))
            self.__proofs.insert(index, open_proof)

    def __handle_proof_step(self, step: Step, undo: bool = False):
        if undo:
            self.__open_proofs[-1].steps.pop()
        else:
            context = self.__step_context(step)
            # The goals will be loaded if used (Lazy Loading)
            self.__open_proofs[-1].steps.append(ProofStep(step, self.__goals, context))

    def __handle_proof_term(
        self, step: Step, index: Optional[int] = None, undo: bool = False
    ):
        if undo:
            index = -1 if index is None else index
            self.__open_proofs.pop(index)
        else:
            index = len(self.__open_proofs) if index is None else index
            # New proof terms can be either obligations or regular proofs
            proof_term, program = self.context.last_term, None
            if self.context.term_type(step) == TermType.OBLIGATION:
                program, statement_context = self.__get_program_context()
            else:
                statement_context = self.__step_context(step)
            self.__open_proofs.insert(
                index, ProofTerm(proof_term, statement_context, [], program)
            )

    def __check_proof_step(self, step: Step, undo: bool = False):
        # Avoids Tactics, Notations, Inductive...
        if self.context.term_type(step) == TermType.OTHER:
            self.__handle_proof_step(step, undo=undo)
        elif self.context.is_proof_term(step):
            self.__handle_proof_term(step, undo=undo)

    def __step(self, step: Step, undo: bool):
        file_change = self.__aux_file.truncate if undo else self.__aux_file.append
        file_change(step.text)
        # Ignore segment delimiters because it affects Program handling
        if self.context.is_segment_delimiter(step):
            return
        # Found [Qed]/[Defined]/[Admitted] or [Proof <exact>.]
        if self.context.is_end_proof(step):
            self.__handle_end_proof(step, undo=undo)
        # New obligations were introduced
        elif self.__has_obligations(step):
            self.__handle_obligations(step, undo=undo)
        # Check if proof step
        elif len(self.open_proofs) > 0 if undo else self.in_proof:
            self.__check_proof_step(step, undo=undo)

    def __find_step(self, range: Range) -> Optional[Tuple[ProofTerm, int, int]]:
        for p, proof in enumerate(self.__proofs):
            if proof.ast.range == range:
                return (proof, p, -1)

            for i, proof_step in enumerate(proof.steps):
                if proof_step.ast.range == range:
                    return (proof, p, i)

        for p, proof in enumerate(self.__open_proofs):
            if proof.step.ast.range == range:
                return (proof, p, -1)

            for i, proof_step in enumerate(proof.steps):
                if proof_step.ast.range == range:
                    return (proof, p, i)

        return None

    def __find_step_index(self, range: Range) -> int:
        for i, step in enumerate(self.steps):
            if step.ast.range == range:
                return i
        raise RuntimeError("There is no step on range: " + repr(range))

    def __get_step(self, step_index):
        self.__aux_file.write("")
        for step in self.steps[: step_index + 1]:
            self.__aux_file.append(step.text)
        self.__aux_file.didChange()
        context = self.__step_context(self.steps[step_index])

        # The goals will be loaded if used (Lazy Loading)
        goals = self.__goals
        return ProofStep(self.steps[step_index], goals, context)

    def __update_libraries(self):
        libraries = _AuxFile.get_libraries(self.__aux_file)
        # Only query Coq for libraries whose physical source is not known
        # yet.  A library that is already present is re-identified from its
        # recorded source, so an in-place dependency update is noticed
        # without loading another project's module with the same logical name.
        libraries_to_locate = [
            lib
            for lib in libraries
            if self.context.get_library_source(lib) is None
            or not os.path.isfile(self.context.get_library_source(lib))
        ]
        last_line = len(self.__aux_file.read().split("\n")) - 1
        for library in libraries_to_locate:
            self.__aux_file.append(f"\nLocate Library {library}.")

        # The didChange is expensive so we only do it if needed
        if len(libraries_to_locate) > 0:
            self.__aux_file.didChange()

        located_sources = {}
        for i, library in enumerate(libraries_to_locate):
            library_file = _AuxFile._parse_located_library(
                self.__aux_file.get_diagnostics(
                    "Locate Library", library, last_line + i + 1
                )
            )
            located_sources[library] = library_file

        for library in libraries:
            library_file = self.context.get_library_source(
                library
            ) or located_sources.get(library)
            if library_file is None:
                raise RuntimeError(
                    f"Could not locate library {library} in the current project"
                )

            try:
                resolved_file, _, identity = _AuxFile.get_library_identity(
                    library,
                    library_file,
                    coq_lsp_options=self.__coq_lsp_options,
                    workspace=self.__workspace_root,
                )
            except Exception:
                # The current context must not keep advertising a library
                # that can no longer be identified/loaded.
                if library in self.context.libraries:
                    self.context.remove_library(library)
                raise
            previous_identity = self.context.get_library_identity(library)
            if (
                library in self.context.libraries
                and previous_identity is not None
                and previous_identity == identity
            ):
                continue

            # Remove the previous version before attempting the reload.  If
            # the reload raises, the context is left without a stale proof
            # conclusion instead of falling back to the previous terms.
            if library in self.context.libraries:
                self.context.remove_library(library)
            library_terms = _AuxFile.get_library(
                library,
                resolved_file,
                self.timeout,
                self.__coq_lsp_options,
                workspace=self.__workspace_root,
                use_disk_cache=self.__use_disk_cache,
                library_hash=identity,
            )
            self.context.add_library(
                library,
                library_terms,
                identity=identity,
                source=resolved_file,
            )

        # Deleted libraries
        for library in [l for l in self.context.libraries.keys() if l not in libraries]:
            self.context.remove_library(library)

    def __find_open_proof_index(self, step: Step) -> int:
        for i, proof in enumerate(self.__open_proofs):
            if proof.step.ast.range > step.ast.range:
                return i
        return len(self.__open_proofs)

    def __find_proof_index(self, step: Step) -> int:
        for i, proof in enumerate(self.__proofs):
            if proof.step.ast.range > step.ast.range:
                return i
        return len(self.__proofs)

    def __local_exec(self, n_steps=1):
        undo = n_steps < 0
        sign = -1 if undo else 1
        step = lambda: self.curr_step if undo else self.prev_step
        change = self.__aux_file.truncate if undo else self.__aux_file.append

        for _ in range(n_steps * sign):
            # HACK: We ignore steps inside a Module Type since they can't
            # be used outside and should be overriden.
            in_module_type = self.context.in_module_type
            # At most, we only need to update 1 proof, so we
            # execute the steps in CoqFile which is faster.
            self._step(sign)
            if in_module_type or self.context.in_module_type:
                continue

            # For ProofFile, we only update AuxFile and the
            # Program context, leaving other proofs as is.
            change(step().text)
            if self.__has_obligations(step()):
                self.__handle_obligations(step(), undo=undo)

    def __add_step(self, index: int):
        step = self.steps[index]
        # Ignore segment delimiters because it affects Program handling
        if self.context.is_segment_delimiter(step):
            pass

        optional = self.__find_step(self.steps[index - 1].ast.range)
        # Handles case where Qed is added
        if self.context.is_end_proof(step):
            # This is not outside of the ifs for performance reasons
            goals = self.__goals(step.ast.range.end)
            index = self.__find_proof_index(step)
            open_index = self.__find_open_proof_index(step) - 1
            self.__handle_end_proof(step, index=index, open_index=open_index)
        # Check if new obligations were introduced
        elif self.__has_obligations(step):
            self.__handle_obligations(step)
        # Allows to add open proofs
        elif self.context.is_proof_term(step):
            # This is not outside of the ifs for performance reasons
            goals = self.__goals(step.ast.range.end)
            if self.__in_proof(goals):
                index = self.__find_open_proof_index(step)
                self.__handle_proof_term(step, index=index)
        # Regular proof steps
        elif optional is not None:
            proof, _, prev = optional
            proof.steps.insert(prev + 1, self.__get_step(index))
            # We should change the goals of all the steps in the same proof
            # after the one that was changed
            # NOTE: We assume the proofs and steps are in the order they are written
            for e in range(prev + 2, len(proof.steps)):
                # The goals will be loaded if used (Lazy Loading)
                proof.steps[e].goals = self.__goals
            if prev + 1 < self.steps_taken:
                # This will force current_goals to refresh if used
                self.__last_end_pos = None

    def __delete_step(self, step: Step):
        # Ignore segment delimiters because it affects Program handling
        if self.context.is_segment_delimiter(step):
            return

        optional = self.__find_step(step.ast.range)
        # Handles case where Qed is deleted
        if self.context.is_end_proof(step):
            index = self.__find_proof_index(step) - 1
            open_index = self.__find_open_proof_index(step)
            self.__handle_end_proof(step, index=index, open_index=open_index, undo=True)
        # Check if new obligations were introduced
        elif self.__has_obligations(step):
            self.__handle_obligations(step, undo=True)
        # Handle regular proof steps
        elif optional is not None:
            proof, proof_index, i = optional
            if i == -1:
                # The proof was deleted
                self.__handle_proof_term(step, index=proof_index, undo=True)
            else:
                proof.steps.pop(i)
                for e in range(i, len(proof.steps)):
                    # The goals will be loaded if used (Lazy Loading)
                    proof.steps[e].goals = self.__goals
                if i <= self.steps_taken:
                    # This will force current_goals to refresh if used
                    self.__last_end_pos = None

    def __get_changes_data(
        self, changes: List[CoqChange]
    ) -> Tuple[List[int], List[int], int]:
        steps: List[Union[Step, CoqAdd]] = self.steps[:]
        adds: List[int] = []  # For Adds, store the index of the new Step
        deletes: List[int] = []  # For Deletes, store the index of the deleted Step
        deleted_steps: List[Step] = []  # Keep the deleted Steps
        new_steps_taken: int = self.steps_taken
        for change in changes:
            if isinstance(change, CoqAdd):
                steps.insert(change.previous_step_index + 1, change)
                if change.previous_step_index + 1 < new_steps_taken:
                    new_steps_taken += 1
            elif isinstance(change, CoqDelete):
                step = steps.pop(change.step_index)
                if change.step_index < new_steps_taken:
                    new_steps_taken -= 1
                    # Ignore CoqAdd, only need to delete original Steps
                    if isinstance(step, Step):
                        deleted_steps.append(step)
        # Get Add indices in final steps
        # Ignore additions after the pointer
        for i, step in enumerate(steps[:new_steps_taken]):
            if isinstance(step, CoqAdd):
                adds.append(i)
        # Get Delete indices in initial steps
        # Ignore deletions after the pointer
        for i, step in enumerate(self.steps[: self.steps_taken]):
            for step in deleted_steps:
                if self.steps[i].ast.range == step.ast.range:
                    deletes.append(i)
        return adds, deletes, new_steps_taken

    def __goals(self, end_pos: Position):
        uri = f"file://{self._path}"
        try:
            return self.coq_lsp_client.proof_goals(TextDocumentIdentifier(uri), end_pos)
        except Exception as e:
            self._handle_exception(e)
            raise e

    def __in_proof(self, goals: Optional[GoalAnswer]):
        return goals is not None and goals.goals is not None

    def __can_close_proof(self, goals: Optional[GoalAnswer]):
        def empty_stack(stack):
            # e.g. [([], [])]
            for tuple in stack:
                if len(tuple[0]) > 0 or len(tuple[1]) > 0:
                    return False
            return True

        goals = goals.goals
        if goals is None:
            return False

        return (
            len(goals.goals) == 0
            and empty_stack(goals.stack)
            and len(goals.shelf) == 0
            and goals.bullet is None
        )

    def __is_proven(self, proof: ProofTerm) -> bool:
        if len(proof.steps) == 0:
            return False
        return (
            self.context.is_end_proof(proof.steps[-1].step)
            and "Admitted" not in proof.steps[-1].step.short_text
        )

    @staticmethod
    def set_library_cache_size(size: Optional[int]):
        """Sets the size of the cache used to store the libraries of the Coq files.

        Args:
            size (Optional[int]): The size of the cache. If None, the cache
                will have no limit.
        """
        _AuxFile.set_cache_size(size)

    @property
    def proofs(self) -> List[ProofTerm]:
        """Gets all the closed proofs in the file and their corresponding steps.

        Returns:
            List[ProofTerm]: Each element has the list of steps for a single
                closed proof of the Coq file. The proofs are ordered by the
                order they are closed on the file. The steps include the
                context used for each step and the goals in that step.
        """
        return self.__proofs

    @property
    def open_proofs(self) -> List[ProofTerm]:
        """Gets all the open proofs in the file and their corresponding steps.

        Returns:
            List[ProofTerm]: Each element has the list of steps for a single
                open proof of the Coq file. The proofs are ordered by the
                order they are opened on the file. The steps include the
                context used for each step and the goals in that step.
        """
        return self.__open_proofs

    @property
    def unproven_proofs(self) -> List[ProofTerm]:
        """Gets all the the open proofs and admitted proofs.

        Returns:
            List[ProofTerm]: All the unproven proofs
        """
        unproven = []

        for proof in self.proofs:
            if not self.__is_proven(proof):
                unproven.append(proof)

        return unproven + self.open_proofs

    @property
    def current_goals(self) -> Optional[GoalAnswer]:
        """Get goals in current position.

        Returns:
            Optional[GoalAnswer]: Goals in the current position if there are goals.
        """
        if self.steps_taken == len(self.steps):
            end_pos = self.prev_step.ast.range.end
        else:
            end_pos = self.curr_step.ast.range.start

        if end_pos != self.__last_end_pos:
            self.__current_goals = self.__goals(end_pos)
            self.__last_end_pos = end_pos

        return self.__current_goals

    @property
    def in_proof(self) -> bool:
        """
        Returns:
            bool: True if the current step is inside a proof.
        """
        return self.__in_proof(self.current_goals)

    @property
    def can_close_proof(self):
        """
        Returns:
            bool: True if the next step can be a [Qed].
        """
        return self.__can_close_proof(self.current_goals)

    def exec(self, nsteps=1) -> List[Step]:
        sign = 1 if nsteps > 0 else -1
        initial_steps_taken = self.steps_taken
        nsteps = min(
            nsteps * sign,
            len(self.steps) - self.steps_taken if sign > 0 else self.steps_taken,
        )
        step = lambda: self.prev_step if sign == 1 else self.curr_step

        for _ in range(nsteps):
            # HACK: We ignore steps inside a Module Type since they can't
            # be used outside and should be overriden.
            in_module_type = self.context.in_module_type
            self._step(sign)
            if in_module_type or self.context.in_module_type:
                continue
            self.__step(step(), sign == -1)

            import_step = self.prev_step if sign == 1 else self.curr_step
            if self.context.expr(import_step)[0] in ["VernacRequire", "VernacImport"]:
                self.__update_libraries()

        last, slice = sign == 1, (initial_steps_taken, self.steps_taken)
        return self.steps[slice[1 - last] : slice[last]]

    def append_step(self, proof: ProofTerm, step_text: str):
        """Appends a step to a proof. This function will change the original file.
        If an exception is thrown the file will not be changed.

        Args:
            proof (ProofTerm): The proof of the file to which the step is added.
            step_text (str): The text of the step to add.

        Raises:
            InvalidFileException: If the file being changed is not valid.
            InvalidAddException: If the file is invalid after adding the step.
        """
        step_index = self.__find_step_index(proof.ast.range)
        self.add_step(step_index + len(proof.steps), step_text)
        if self.steps_taken == step_index + len(proof.steps) + 1:
            self.exec(1)

    def pop_step(self, proof: ProofTerm):
        """Removes the last step from a proof. This function will change the original file.
        If an exception is thrown the file will not be changed.

        Args:
            proof (ProofTerm): The proof of the file from which the step is removed.

        Raises:
            InvalidFileException: If the file being changed is not valid.
            InvalidDeleteException: If the file is invalid after removing the step.
        """
        step_index = self.__find_step_index(proof.ast.range)
        self.delete_step(step_index + len(proof.steps))

    def change_proof(self, proof: ProofTerm, proof_changes: List[ProofChange]):
        """Changes the steps of a proof transactionally.
        If an exception is thrown the file will not be changed.

        Args:
            changes (List[ProofChange]): The changes to be applied to the proof.

        Raises:
            InvalidFileException: If the file being changed is not valid.
            InvalidChangeException: If the file is invalid after applying the changes.
            NotImplementedError: If the changes contain an unknown ProofChange.
        """
        step_index = self.__find_step_index(proof.ast.range)
        changes: List[CoqChange] = []
        offset = len(proof.steps)

        for change in proof_changes:
            if isinstance(change, ProofPop):
                changes.append(CoqDelete(step_index + offset))
                offset -= 1
            elif isinstance(change, ProofAppend):
                changes.append(CoqAdd(change.step_text, step_index + offset))
                offset += 1

        self.change_steps(changes)

    def add_step(self, previous_step_index: int, step_text: str):
        # We need to calculate this here because the _add_step
        # will possibly change the steps_taken
        processed = self.steps_taken > previous_step_index + 1
        self._make_change(self._add_step, previous_step_index, step_text)
        if processed:
            n_steps = self.steps_taken - previous_step_index - 2
            self.__local_exec(-n_steps)  # Backtrack until added step
            self._step(-1)  # Ignore added step while backtracking
            self.__local_exec()  # Execute added step
            self.__add_step(previous_step_index + 1)
            self.__local_exec(n_steps)  # Execute until starting point

    def delete_step(self, step_index: int) -> None:
        deleted = self.steps[step_index]  # Get step before deletion
        # We need to calculate this here because the _delete_step
        # will possibly change the steps_taken
        processed = self.steps_taken > step_index
        self._make_change(self._delete_step, step_index)
        if processed:
            self.__delete_step(deleted)

    def change_steps(self, changes: List[CoqChange]):
        adds, deletes, new_steps_taken = self.__get_changes_data(changes)
        old_steps_taken = self.steps_taken

        nsteps = 0 if len(deletes) == 0 else max(0, self.steps_taken - deletes[0])
        nsteps = nsteps if len(adds) == 0 else max(nsteps, self.steps_taken - adds[0])
        self.__local_exec(-nsteps)  # Step back until first Add/Delete

        # Delete ProofSteps in ProofFile before Steps are deleted in CoqFile
        # NOTE: Traversed in reverse order to ensure that proof steps are deleted before
        # the corresponding proof term. This is to avoid popping the proof term too early
        for delete in reversed(deletes):
            self.__delete_step(self.steps[delete])
        try:
            super().change_steps(changes)  # Apply (faster) changes in CoqFile
        except InvalidChangeException as e:
            # Rollback deleted steps
            for delete in deletes:
                self.__add_step(delete)
            self.__local_exec(old_steps_taken - self.steps_taken)
            raise e

        # Add ProofSteps to ProofFile after Steps are added to CoqFile
        for add in adds:
            self.__add_step(add)
        self.__local_exec(new_steps_taken - self.steps_taken)

    def close(self):
        super().close()
        self.__aux_file.close()

    @staticmethod
    def clear_disk_cache():
        cache_loc = _AuxFile.get_coqpyt_disk_cache_loc()
        if cache_loc is not None and os.path.exists(cache_loc):
            shutil.rmtree(cache_loc, ignore_errors=True)
