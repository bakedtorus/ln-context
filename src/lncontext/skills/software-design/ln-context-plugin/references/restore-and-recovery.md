# Backups, restoring a lost store, and merging a split one

**Export once, right before the git commit that carries the records**, and commit `ln_context_backup/` in that commit. Not every turn: each call rewrites the whole export, and only the copy a commit carries is read. The response names the path it wrote; from a worktree wired with `--use-main-store` that is the main checkout. When branches conflict over the backup, take one side's directory whole and export once after the merge. Keep the backup directory for backups only.

**Restoring brings a store back on the machine that lost it. It is never a way to share one.** Pouring a colleague's backup into your store gives the same numbers over different content. To read what a teammate decided, read the JSONL in their `ln_context_backup/`. A restore pours only into an empty store; a store with content is moved aside first and kept until the restore has succeeded. The command is the installer's:

```bash
python -m lninstaller restore <project>/.ln_context/store.sqlite3 <project>/ln_context_backup
```

**Merging a store that was split by accident is the recovery merge**, reviewed node by node. The owner of the receiving store registers the other one beside it:

```bash
python -m lninstaller recovery add-source <project>/.ln_context <name> <other store.sqlite3 or its ln_context_backup>
```

From there it is tools of the receiving store. `plan_recovery_merge(source_name, scope_root_nos)` groups the source's subtrees into bundles: one already standing in the target is reused, one depending on nodes outside the scope is held, one resembling existing content waits for a decision. `get_recovery_merge` shows the plan and the evidence; `decide_recovery_bundle` takes `add_under`, `reuse_identical`, `split` or `defer`, each with a reason; `rehearse_recovery_merge` runs the apply and rolls it back; `apply_recovery_merge` writes everything under new numbers in one transaction and leaves a receipt. `get_recovery_origin(node_no)` says where an imported node came from. Numbers written inside old bodies still name the source's nodes.

More about backups and the commands: `python -m lninstaller help backup`.
