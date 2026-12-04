# The dictionary's timers on the machine that writes

Units for a user's systemd on the machine where the writers run (the owner's laptop).

    cp lexicon/systemd/almonium-lexicon-repair.* ~/.config/systemd/user/
    systemctl --user daemon-reload && systemctl --user enable --now almonium-lexicon-repair.timer

`almonium-lexicon-repair` runs `repair_v4.py --mend 20` every ten minutes: it looks at the written
entries that changed, mends the broken ones (a rule, then a small paid call, then one rewrite) and
records each in `out/repair/`. Every machine that writes runs it and mends only what it wrote itself (the Oracle host has its own timer, from
infra), so no word is paid for twice. The paths
in the service are the owner's checkout; change both lines on another machine.
