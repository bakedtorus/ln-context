"""lnprofilehome — where a user's settings for the ln packages live on this machine: the profile home.

One profile home stands per kind of environment, under ``~/.ln-context-profiles/oss/v1/<environment key>/``, or at the path
``LN_CONTEXT_PROFILE_HOME`` names. :mod:`.environment_descriptor` observes the environment and folds it into that key;
:mod:`.profile_place` chooses the root, reads and writes its role marker, and finds the profile homes of a previous key
schema beside it. Each package keeps its own part of the home and hands this package the names of its part where a
judgement needs them; this package knows none of them.

Module boundary: this package imports lnportableio and the standard library, and no other ln package;
every ln package may import it. The package head imports nothing.
"""
