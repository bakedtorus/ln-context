"""Two unidentified calls must remain distinct; their path alone is no call id."""
from lncontextservice.hooks.observed_path import ObservedPath, OP_READ
from lncontextservice.hooks.observed_paths_file import ObservedPathsFile


def test_missing_call_identity_keeps_both_received_observations(tmp_path):
    sink = ObservedPathsFile(tmp_path / "observed.jsonl")
    first = ObservedPath("/same.py", OP_READ, 1.0, session_id="session", source_namespace="local", host="codex")
    second = ObservedPath("/same.py", OP_READ, 2.0, session_id="session", source_namespace="local", host="codex")
    assert sink.append(first) is None
    assert sink.append(second) is None
    assert [row.at for row in sink.snapshot().entries] == [1.0, 2.0]
