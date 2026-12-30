"""lninstallbase — the installer framework every module installer stands on.

It holds what more than one installer uses: the outcome and verdict values, config reading, the problem report, the
progress stream and the run log, the output sections, child processes, step failures, the Windows short path, the
record of daemon starts in one run, the installer's locations, and the gathered installer names. It imports no ln
package but lnportableio; the installer of ln-context (lncontextservice) and the
whole installation (lninstaller) import it.
"""
