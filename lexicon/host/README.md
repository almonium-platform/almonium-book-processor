# The server's four programs

What the Oracle host's timers run around the scripts in `lexicon/`. They were in the infra
repository until 4 December 2026; infra now holds only the timers and units, and its
`playbook-setup-lexicon-workspace.yaml` installs these four from this checkout into
`/usr/local/sbin` (root-owned, since `reconcile-writers` runs as root to start and stop units).
After changing one, run infra's "Set Up Lexicon Workspace" workflow.

- `reconcile-writers` (every 2 minutes): makes the running writers match the studio's Entries page.
- `publish-entries` (every 5 minutes): ingests what is new and publishes it to the dictionary service.
- `repair-entries` (every 10 minutes): mends the broken entries this host wrote.
- `answer-wanted` (always running, `almonium-lexicon-wanted.service`): writes and publishes the entry
  a reader is waiting for. It reads `answer_wanted.py` when it starts, so a change to that script
  reaches the host when the workflow restarts the unit.
