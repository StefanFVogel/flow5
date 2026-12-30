"""The directory the MCP server may read and write files in."""

import os
from dataclasses import dataclass
from pathlib import Path

WORKSPACE_ENV = "FLOW5_MCP_WORKSPACE"


@dataclass(frozen=True)
class Workspace:
    """File access of the server, confined to one directory tree.

    The root is ``$FLOW5_MCP_WORKSPACE`` or the server's working directory. Relative paths are
    taken relative to the root; paths that leave it (``..``, absolute paths elsewhere, symlinks out)
    are rejected, so a client cannot read or overwrite arbitrary files of the user.
    """

    root: Path

    @classmethod
    def from_environment(cls) -> "Workspace":
        """Workspace at ``$FLOW5_MCP_WORKSPACE``, else at the current directory."""
        return cls(Path(os.environ.get(WORKSPACE_ENV) or Path.cwd()).resolve())

    def existing_file(self, path: str) -> Path:
        """An existing file inside the workspace.

        Raises:
            ValueError: If the path is outside the workspace or not an existing file.
        """
        resolved = self._inside(path)
        if not resolved.is_file():
            raise ValueError(f"no such file {path!r} in the workspace {self.root}")
        return resolved

    def new_file(self, path: str) -> Path:
        """A file to write inside the workspace; its folder must exist, an existing file is overwritten.

        Raises:
            ValueError: If the path is outside the workspace, is a folder, or its folder does not exist.
        """
        resolved = self._inside(path)
        if resolved.is_dir() or not resolved.parent.is_dir():
            raise ValueError(f"cannot write {path!r}: give a file name in an existing folder of {self.root}")
        return resolved

    def _inside(self, path: str) -> Path:
        resolved = (self.root / path).resolve()
        if not resolved.is_relative_to(self.root):
            raise ValueError(f"{path!r} is outside the workspace {self.root} (set {WORKSPACE_ENV} to change it)")
        return resolved
