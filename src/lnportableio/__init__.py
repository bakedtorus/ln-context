"""lnportableio — file and child-output I/O that behaves the same on Windows and POSIX.

One module per intent: :mod:`.binary_file` (descriptors of byte files and of directories), :mod:`.text_file` (the text
files ln-context writes: UTF-8 and LF on every platform), :mod:`.preserved_text` (a person's file, kept byte for byte
in its line endings), :mod:`.child_output` (a child process's output bytes, decoded strictly with line endings
normalised), :mod:`.exclusive_file` (a file created exclusively; a failure after the create removes it)
and :mod:`.file_lock` (the sidecar file lock, directory fsync and UTF-8 streams). Outside this package, src does not call the platform's file I/O directly; the gate
``tests/test_portable_io_gate.py`` counts the calls that are left. :mod:`.loopback_endpoint` holds the
loopback names and the one open function every urllib request goes through.
:mod:`.secret_store` and :mod:`.windows_secret_store` (one secret in the OS credential store, through the platform's
tool) and :mod:`.local_paths` (this user's local cache and runtime area, chosen by the OS convention), and :mod:`.git_checkout`
(what Git says about a path: its main checkout, its worktree root and common directory, a repository's worktrees)
stand here for every package. :mod:`.process_start_time` (a process's start time as the OS keeps it, so a pid given again
is told from the process that had it).


Module boundary: standard library only; every ln package may import it and it imports none of them.
The package head imports nothing — callers import the module they need.
"""
