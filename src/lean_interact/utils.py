import logging
import os
import platform
import re
import shutil
import subprocess
from dataclasses import dataclass
from os import PathLike
from pathlib import Path

import psutil
from rich.logging import RichHandler

from lean_interact.ranges import (
    ClampedRange,
    ReadResult,
    SampleBuffer,
    Span,
    adjacent_reads,
    clamp_bounds,
    clamp_range,
    full_read,
    read,
    read_length,
    read_range,
    read_span,
    read_window,
    spans_compose,
)

logger = logging.getLogger("lean_interact")
logger.setLevel("INFO")
handler = RichHandler(rich_tracebacks=True)
handler.setLevel("NOTSET")
handler.setFormatter(logging.Formatter("%(message)s", datefmt="[%X]"))
logger.handlers = []
logger.addHandler(handler)


ROOT_DIR = Path(__file__).resolve().parent
DEFAULT_CACHE_DIR = ROOT_DIR / "cache"
DEFAULT_REPL_GIT_URL = "https://github.com/augustepoiroux/repl"
DEFAULT_REPL_VERSION = "v1.3.19"

os.makedirs(DEFAULT_CACHE_DIR, exist_ok=True)


def get_total_memory_usage(proc: psutil.Process):
    """Get total resident memory usage of a process and its children (in bytes)."""
    try:
        return proc.memory_info().rss + sum(child.memory_info().rss for child in proc.children(recursive=True))
    except psutil.NoSuchProcess:
        return 0


def _limit_memory(max_mb: int | None):
    """Limit the memory usage of the current process."""
    if max_mb is None:
        return
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (max_mb * 1024 * 1024, max_mb * 1024 * 1024))
        # logger.info("Memory usage limited to %d MB", max_mb)
    except ValueError:
        # logger.warning("Failed to set memory limit to %d MB.", max_mb)
        pass
    except ImportError:
        # logger.warning("Memory limits not supported on this platform.")
        pass
    except Exception as e:
        # logger.warning("Error while setting memory limit: %s", e)
        pass


def clear_cache():
    shutil.rmtree(DEFAULT_CACHE_DIR, ignore_errors=True)


def parse_lean_version(lean_version: str) -> str:
    """
    Parse the Lean version from a string.
    """
    lean_version = lean_version.removeprefix("leanprover/lean4:")
    if not lean_version.startswith("v4"):
        raise ValueError("Unable to parse Lean version format!")
    return lean_version


def get_project_lean_version(project_dir: str | PathLike) -> str | None:
    """
    Get the Lean version used in a project.
    """
    project_dir = Path(project_dir)
    toolchain_file = project_dir / "lean-toolchain"
    if toolchain_file.is_file():
        with open(toolchain_file, "r", encoding="utf-8") as f:
            content = f.read().strip()
            try:
                return parse_lean_version(content)
            except ValueError:
                return None
    return None


def check_lake(lake_path: str | PathLike, verbose: bool = False) -> None:
    """
    Check if the lake executable is available and can be executed.
    """
    lake_path = Path(lake_path)

    try:
        result = subprocess.run(
            [str(lake_path), "--version"],
            stdout=None if verbose else subprocess.PIPE,
            stderr=None if verbose else subprocess.PIPE,
            text=True,
        )
    except FileNotFoundError as e:
        raise RuntimeError(
            f"Lean 4 build system executable not found at `{lake_path}`: {e}. "
            "You can try to run `install-lean` or follow: https://leanprover-community.github.io/get_started.html"
        ) from e

    if result.returncode != 0:
        raise RuntimeError(
            f"Lean 4 build system (`{lake_path}`) failed with exit code {result.returncode}.\n"
            f"stdout:\n{result.stdout}\n\nstderr:\n{result.stderr}"
        )


def check_windows_long_paths():
    """Check if long paths are enabled if running on Windows."""
    if platform.system() != "Windows":
        return

    # Try to check if long paths are enabled via registry key
    try:
        import winreg

        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem")  # type: ignore
        value, _ = winreg.QueryValueEx(key, "LongPathsEnabled")  # type: ignore
        if value == 1:
            logger.info("Windows long paths already enabled")
        else:
            logger.info("For optimal use on Windows, enable long paths by running this command as administrator:")
            logger.info(
                'New-ItemProperty -Path "HKLM:\\SYSTEM\\CurrentControlSet\\Control\\FileSystem" -Name LongPathsEnabled -Value 1 -PropertyType DWord -Force'
            )
    except Exception as e:
        logger.warning(f"Could not check Windows long path setting: {e}")

    # Check if git core.longpaths is already configured
    result = subprocess.run(
        ["git", "config", "--get", "core.longpaths"],
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    if result.returncode == 0 and result.stdout.strip() == "true":
        logger.info("Git already configured for long paths")
    else:
        logger.info("For optimal use on Windows, configure git for long paths by running:")
        logger.info("git config --global core.longpaths true")


if platform.system() == "Windows":
    check_windows_long_paths()


def install_lean():
    """
    Install Lean 4 version manager (elan) in a cross-platform compatible way.
    Uses platform-specific methods for Windows, macOS, and Linux.
    """
    try:
        os_name = platform.system()
        logger.info("Detected operating system: %s", os_name)

        if os_name == "Windows":
            # Check long path support on Windows before installing Lean
            check_windows_long_paths()

            # Windows installation - use PowerShell with proper error handling
            logger.info("Installing elan for Windows...")

            # Download the PowerShell script
            dl_cmd = "curl -O --location https://raw.githubusercontent.com/leanprover/elan/master/elan-init.ps1"
            subprocess.run(dl_cmd, shell=True, check=True)

            ps_cmd = "powershell -ExecutionPolicy Bypass -Command \"& './elan-init.ps1' -NoPrompt $true -DefaultToolchain stable\""
            subprocess.run(ps_cmd, shell=True, check=True)

            cleanup_cmd = "del elan-init.ps1"
            subprocess.run(cleanup_cmd, shell=True, check=True)

            logger.info(
                "Elan has been installed. You may need to restart your terminal for the PATH changes to take effect."
            )

        else:  # Unix-like systems
            if os_name in ["Linux", "Darwin"]:
                command = "curl https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh -sSf | sh -s -- -y --default-toolchain stable"
            else:
                raise RuntimeError(
                    f"Unsupported operating system: {os_name}. Please install elan manually: "
                    "https://leanprover-community.github.io/get_started.html"
                )

            subprocess.run(command, shell=True, check=True)

            # Add to PATH in common shell config files
            user_home = Path.home()
            shell_configs = [".bashrc", ".zshrc", ".bash_profile", ".profile"]
            for config_name in shell_configs:
                config_path = user_home / config_name
                if config_path.exists():
                    try:
                        with open(config_path, "a", encoding="utf-8") as file:
                            file.write('\nexport PATH="$HOME/.elan/bin:$PATH"\n')
                        logger.info("Added elan to PATH in %s", config_path)
                    except Exception as e:
                        logger.warning("Could not modify %s: %s", config_path, e)

            logger.info("Please restart your terminal or run 'source ~/.profile' to update your PATH")

        logger.info("Lean installation completed successfully.")

    except subprocess.CalledProcessError as e:
        logger.warning(
            "An error occurred during Lean installation: %s\n"
            "Please check https://leanprover-community.github.io/get_started.html for more information.",
            e,
        )
        raise e
    except Exception as e:
        logger.warning(
            "Unexpected error during Lean installation: %s\nPlease try installing manually: https://leanprover-community.github.io/get_started.html",
            e,
        )
        raise e


def indent_code(code: str, nb_spaces: int = 2) -> str:
    return "\n".join(" " * nb_spaces + line for line in code.split("\n"))


def compress_newlines(lean_code: str):
    # compress lines containing only whitespaces
    lean_code = re.sub(r"^\s+$", "", lean_code, flags=re.MULTILINE)
    # Compress multiple consecutive newlines
    lean_code = re.sub(r"\n\n+", "\n\n", lean_code)
    lean_code = lean_code.lstrip()
    if lean_code.endswith("\n"):
        lean_code = lean_code.rstrip() + "\n"
    return lean_code


@dataclass(frozen=True)
class CommentSpan:
    """A comment range together with its closure state."""

    start: int
    end: int
    closed: bool
    multiline: bool
    requested_start: int | None = None
    requested_end: int | None = None

    def __iter__(self):
        yield self.start
        yield self.end

    def __eq__(self, other):
        if isinstance(other, CommentSpan):
            return (
                self.start == other.start
                and self.end == other.end
                and self.closed == other.closed
                and self.multiline == other.multiline
                and self.requested_start == other.requested_start
                and self.requested_end == other.requested_end
            )
        if isinstance(other, (tuple, list)) and len(other) == 2:
            return self.start == other[0] and self.end == other[1]
        return NotImplemented

    def __hash__(self) -> int:
        return hash((self.start, self.end, self.closed, self.multiline, self.requested_start, self.requested_end))

    @property
    def actual_range(self) -> tuple[int, int]:
        return (self.start, self.end)

    @property
    def requested_range(self) -> tuple[int | None, int | None]:
        return (self.requested_start, self.requested_end)

    @property
    def range(self) -> tuple[int, int]:
        return self.actual_range

    @property
    def length(self) -> int:
        return max(0, self.end - self.start)

    @property
    def complete(self) -> bool:
        return self.closed

    @property
    def pending(self) -> bool:
        return not self.closed

    @property
    def open(self) -> bool:
        return not self.closed

    @property
    def candidate(self) -> bool:
        return not self.closed


def lean_comment_spans(
    lean_code: str, multiline_comment_suffix: str = "", remove_single_line_comments: bool = True
) -> list[CommentSpan]:
    """Extract comment ranges and retain closure metadata for each range."""
    code_length = len(lean_code)
    open_token = "/-" + multiline_comment_suffix
    close_token = multiline_comment_suffix + "-/"

    tokens: list[tuple[int, str, int]] = []
    for match in re.finditer(re.escape(open_token), lean_code):
        tokens.append((match.start(), "open", match.end()))
    for match in re.finditer(re.escape(close_token), lean_code):
        tokens.append((match.start(), "close", match.end()))
    tokens.sort(key=lambda token: (token[0], 0 if token[1] == "open" else 1))

    multiline_spans: list[CommentSpan] = []
    stack: list[tuple[int, int]] = []
    for start, kind, end in tokens:
        if kind == "open":
            stack.append((start, end))
        elif stack:
            request_start, _ = stack.pop()
            multiline_spans.append(
                CommentSpan(
                    start=request_start,
                    end=max(request_start, min(end, code_length)),
                    closed=True,
                    multiline=True,
                    requested_start=request_start,
                    requested_end=min(end, code_length),
                )
            )
        else:
            multiline_spans.append(
                CommentSpan(
                    start=0,
                    end=min(end, code_length),
                    closed=True,
                    multiline=True,
                    requested_start=0,
                    requested_end=min(end, code_length),
                )
            )

    for start, _ in stack:
        multiline_spans.append(
            CommentSpan(
                start=start,
                end=code_length,
                closed=False,
                multiline=True,
                requested_start=start,
                requested_end=None,
            )
        )

    if remove_single_line_comments:
        for match in re.finditer(r"--", lean_code):
            newline = lean_code.find("\n", match.start())
            end = code_length if newline < 0 else newline
            multiline_spans.append(
                CommentSpan(
                    start=match.start(),
                    end=max(match.start(), end),
                    closed=True,
                    multiline=False,
                    requested_start=match.start(),
                    requested_end=max(match.start(), end),
                )
            )

    ordered = sorted(multiline_spans, key=lambda span: (span.start, span.end))
    merged: list[CommentSpan] = []
    for span in ordered:
        if merged and span.start <= merged[-1].end:
            previous = merged[-1]
            requested_end = (
                None
                if previous.requested_end is None or span.requested_end is None
                else max(previous.requested_end, span.requested_end)
            )
            merged[-1] = CommentSpan(
                start=previous.start,
                end=max(previous.end, span.end),
                closed=previous.closed and span.closed,
                multiline=previous.multiline or span.multiline,
                requested_start=previous.requested_start,
                requested_end=requested_end,
            )
        else:
            merged.append(span)
    return merged


lean_comments_spans = lean_comment_spans
LeanCommentRange = CommentSpan


def lean_comments_ranges(
    lean_code: str, multiline_comment_suffix: str = "", remove_single_line_comments: bool = True
) -> list[tuple[int, int]]:
    """Extract the ranges of Lean comments from a Lean code snippet."""
    return [
        span.actual_range
        for span in lean_comment_spans(
            lean_code,
            multiline_comment_suffix=multiline_comment_suffix,
            remove_single_line_comments=remove_single_line_comments,
        )
    ]


def remove_lean_comments(lean_code: str) -> str | None:
    try:
        comment_ranges = lean_comments_ranges(lean_code)

        new_lean_code = ""
        prev_start = 0
        for start, end in comment_ranges:
            new_lean_code += lean_code[prev_start:start]
            prev_start = end

        new_lean_code += lean_code[prev_start:]
        return new_lean_code

    except Exception:
        return None


def split_implementation(declaration: str, start: int = 0):
    # for a theorem, an implementation is the proof
    if ":=" in declaration:
        # we have to be careful here as ":=" can be used inside the declaration itself
        indices = set([m.start() for m in re.finditer(r":=", declaration)])

        # we remove the ones related to "let", "haveI", ... declarations
        for keyword in ["let", "haveI"]:
            regex = rf"{keyword}\s+\S*?\s*(:=)"
            decl_indices = set([m.start(1) for m in re.finditer(regex, declaration)])
            indices = indices - decl_indices

        # implementation using pcre2 blows up the memory, and it turns out it is faster to use a python loop
        counters = {"(": 0, "{": 0, "[": 0}
        closing = {")": "(", "}": "{", "]": "["}
        for i, c in enumerate(declaration[start:]):
            if c in counters:
                counters[c] += 1
            elif c in [")", "}", "]"]:
                counters[closing[c]] -= 1
            if all([v == 0 for v in counters.values()]) and (i + start) in indices:
                return i + start
    return None


def split_conclusion(declaration: str, start: int = 0) -> int | None:
    counters = {"(": 0, "{": 0, "[": 0}
    closing = {")": "(", "}": "{", "]": "["}
    for i, c in enumerate(declaration[start:]):
        if c in counters:
            counters[c] += 1
        elif c in [")", "}", "]"]:
            counters[closing[c]] -= 1
        if all([v == 0 for v in counters.values()]) and c == ":":
            return i + start
    return None


def clean_theorem_string(theorem_string: str, new_theorem_name: str = "dummy", add_sorry: bool = True) -> str | None:
    """Clean a theorem string by removing the proof, comments, and updating the theorem name.
    This method assumes that no other declarations are present in the theorem string."""
    try:
        # clean the theorem string
        clean_formal = remove_lean_comments(theorem_string)
        if clean_formal is None:
            raise ValueError("Comment removal failed.")
        clean_formal = clean_formal.strip()

        # we remove the first part of the string until the first "theorem" or "lemma" keyword
        theorem_decl_keywords = "|".join(["theorem", "lemma", "example"])
        re_match = re.search(rf"\b{theorem_decl_keywords}\s", clean_formal)
        if re_match is None:
            raise ValueError("Theorem declaration keyword not found.")
        idx_theorem = re_match.start()
        clean_formal = clean_formal[idx_theorem:]

        # if a proof is provided we remove it
        idx_implement = split_implementation(clean_formal)
        if idx_implement is not None:
            clean_formal = clean_formal[:idx_implement].strip()

        # remove "theorem" and the theorem name
        if clean_formal.strip().startswith("example"):
            clean_formal = re.sub(r"^[^\s]+", "", clean_formal).strip()
        else:
            clean_formal = re.sub(r"^[^\s]+", "", clean_formal).strip()
            clean_formal = re.sub(r"^[^\s:({\[]+", "", clean_formal).strip()
        clean_formal = f"theorem {new_theorem_name} " + clean_formal
        if add_sorry:
            clean_formal += " := by sorry"
        return clean_formal
    except Exception:
        return None


def extract_last_theorem(lean_code: str) -> int:
    """Extract the last theorem from a Lean code snippet. It assumes that the Lean code snippet ends with a theorem."""
    comments_ranges = lean_comments_ranges(lean_code)

    # find last theorem by looking for `theorem` keyword surrounded by whitespaces, or by being at the beginning of the string
    theorem_decl_keywords = ["theorem", "lemma", "example"]
    theorem_indices = []
    for keyword in theorem_decl_keywords:
        theorem_indices += [m.start() for m in re.finditer(rf"\b{keyword}\s", lean_code)]

    # remove matches that are inside comments
    theorem_indices = [idx for idx in theorem_indices if not any(start <= idx <= end for start, end in comments_ranges)]

    if not theorem_indices:
        raise ValueError(f"No theorem found in the provided Lean code:\n{lean_code}")

    return theorem_indices[-1]


def clean_last_theorem_string(lean_code: str, new_theorem_name: str = "dummy", add_sorry: bool = False) -> str:
    """Clean the last theorem string from a Lean code snippet. It assumes that the Lean code snippet ends with a theorem."""
    idx_last_theorem = extract_last_theorem(lean_code)
    clean_thm = clean_theorem_string(lean_code[idx_last_theorem:], new_theorem_name, add_sorry=add_sorry)
    if clean_thm is not None:
        return lean_code[:idx_last_theorem] + clean_thm

    raise ValueError(f"Theorem extraction failed for the following Lean code:\n{lean_code}")


class _GitUtilities:
    """Utility class that wraps a git repository with improved error handling."""

    def __init__(self, repo_path: str | PathLike):
        """
        Initialize with a path to a git repository.

        Args:
            repo_path: Path to the git repository
        """
        from git import Repo

        self._repo = Repo(repo_path)

    def safe_checkout(self, revision: str) -> bool:
        """
        Safely checkout a git revision.

        Args:
            revision: The revision to checkout (tag, branch, commit hash)

        Returns:
            True if checkout was successful, False otherwise
        """
        from git import GitCommandError

        try:
            self._repo.git.checkout(revision)
            logger.debug("Successfully checked out revision: %s", revision)
            return True
        except GitCommandError as e:
            logger.debug("Failed to checkout revision '%s': %s", revision, e)
            return False

    def safe_fetch(self, remote_name: str = "origin") -> bool:
        """
        Safely fetch from remote repository.

        Args:
            remote_name: Name of the remote to fetch from

        Returns:
            True if fetch was successful, False otherwise
        """
        try:
            self._repo.remote(remote_name).fetch()
            logger.debug("Successfully fetched from remote: %s", remote_name)
            return True
        except Exception as e:
            logger.warning("Failed to fetch from remote '%s': %s", remote_name, e)
            return False

    def safe_pull(self, remote_name: str = "origin") -> bool:
        """
        Safely pull from remote repository.

        Args:
            remote_name: Name of the remote to pull from

        Returns:
            True if pull was successful, False otherwise
        """
        try:
            self._repo.remote(remote_name).pull()
            logger.debug("Successfully pulled from remote: %s", remote_name)
            return True
        except Exception as e:
            logger.warning("Failed to pull from remote '%s': %s", remote_name, e)
            return False

    def safe_reset_hard(self, target: str) -> bool:
        """
        Safely perform a hard reset to target.

        Args:
            target: The target to reset to

        Returns:
            True if reset was successful, False otherwise
        """
        try:
            self._repo.git.reset("--hard", target)
            logger.debug("Successfully reset to: %s", target)
            return True
        except Exception as e:
            logger.warning("Failed to reset to '%s': %s", target, e)
            return False

    def update_submodules(self) -> bool:
        """
        Update git submodules recursively.

        Returns:
            True if submodule update was successful, False otherwise
        """
        try:
            self._repo.submodule_update(init=True, recursive=True)
            logger.debug("Successfully updated submodules")
            return True
        except Exception as e:
            logger.warning("Failed to update submodules: %s", e)
            return False

    def get_current_branch_name(self) -> str | None:
        """
        Get the current branch name.

        Returns:
            Current branch name or None if detached HEAD
        """
        try:
            return self._repo.active_branch.name
        except Exception:
            return None

    def branch_exists_locally(self, branch_name: str) -> bool:
        """
        Check if a branch exists locally.

        Args:
            branch_name: Name of the branch to check

        Returns:
            True if branch exists locally, False otherwise
        """
        return branch_name in [head.name for head in self._repo.heads]

    def remote_ref_exists(self, ref_name: str, remote_name: str = "origin") -> bool:
        """
        Check if a remote reference exists.

        Args:
            ref_name: Name of the reference to check
            remote_name: Name of the remote

        Returns:
            True if remote reference exists, False otherwise
        """
        try:
            remote = self._repo.remote(remote_name)
            return ref_name in [ref.name for ref in remote.refs]
        except Exception:
            return False
