# Individual practical exam mode

This fork adds private, per-team participation flags. A Blue team pastes the
contents of the text file installed on its assigned workstation into the Exam
login page. The flag can be used for repeated logins; the first successful
submission records one participation event and awards the configured attendance
credit. A database unique constraint and one transaction protect the award from
concurrent or repeated submissions.

Blue users see the Overview page with their total points, service and threat
check points, and each check's latest status. Check names can be shown or
obscured in the competition configuration. The public
scoreboard, service/check pages, injects, flags, team data, and their APIs are
unavailable to Blue users. White accounts retain the normal password login and
instructor pages. Service checks, scoring, and the configured check ports
continue to operate on the server.

Set `exam_display` on each service in `competition.yaml` to control its overview
label and score category:

- `name` shows the configured service name and makes it a service penalty.
- `finding` shows an anonymous `Finding N` label while failing or unchecked,
  shows the configured service name while its latest check is passing, and
  counts its points under Threats.
- `threat` shows an anonymous `Threat N` label while failing or unchecked,
  shows the configured service name while its latest check is passing, and
  counts its points under Threats.

The default is `finding`, which keeps failing/unchecked items anonymous while
revealing each check's configured name as it passes (and hiding it again if the
check later fails). The overview shows earned/max points for the total and each
threat, and the points currently lost to down services; the total includes the
attendance credit.

## Exam grade out of 100

The Blue overview and the white-team grade sheet use the same grade:

- Attendance is earned once the team submits its exam flag.
- The other `100 - attendance` points are split evenly across that team's
  threats (`finding` or `threat`). A threat earns its share only while its
  latest completed result passes. A failed or not-yet-run threat earns 0; a
  later pass restores its points. When the split does not divide evenly, the
  earliest threats get one extra point, so the maximum is still exactly 100.
- Named services (`name`, such as SSH and HTTP) add nothing. Each one subtracts
  half of a threat's share while its latest completed result is down, rounded
  half up. A service that passes or has not been checked yet subtracts nothing.
- Totals never go below 0.

With attendance at 50 and five threats, each threat is 10 points and SSH or HTTP
being down costs 5 each.

The `points` value on each service in `competition.yaml` does not change the
exam grade. It still drives the white-team scoreboard, along with inject and
manual adjustment points, which are not part of the exam grade.

Threat-hunting checks should pass when the machine is in the expected clean
state. For example, a check for an unauthorized SSH key should pass when that
key is absent and fail while it exists. Availability checks for SSH or a website
should pass while the service is reachable.

## Grade sheet and attendance

White team can open Admin, Exam Grades. It lists every Blue team with
attendance and each check by its real name as `Up`, `Down`, or blank when no
check has finished, plus the total out of 100. **Download CSV** keeps the
same columns and adds history to each check cell, e.g. `Down [PPPPT] 9P 0F 1T`.
`Down` is the stored grade status. The letters show up to five results, oldest
first; the labeled counts cover the 10 minutes ending at the latest finished
scoring round. `P` = pass, `F` = fail, and `T` = recorded timeout. Only the latest
completed result for each check in each round is counted; missing results are
not counted. If the window has no results for a check, its cell keeps just the
stored status (or stays blank if it has never completed).

History does not change the grade. Download after the intended final round
finishes and before any further rounds are scored to capture the exam snapshot.

Set attendance (0 to 100) on that page. Saving it changes the split for every
team and updates the credit already awarded to teams that have logged in.

A new database starts with `exam_participation_points` from `[OPTIONS]` in
`engine.conf` (or `SCORINGENGINE_EXAM_PARTICIPATION_POINTS`), 100 by default and
limited to 0 to 100. Once saved on the admin page, that value wins over the
config file.

When deploying this fork to an existing installation, rebuild and start the
Compose stack so bootstrap applies pending database migrations before the web
and engine containers start:

```sh
docker compose up -d --build
```

Whenever bootstrap runs, it applies pending migrations. For a fresh database,
it creates all model tables and stamps the current Alembic head.

## Generate a practical exam

Create the team config, VM addresses, team logins, and Salt flag data in one
command. The only required inputs are the first VM IPv4 address and the number
of teams:

```sh
sudo python3 bin/generate_blue_teams.py 24 --start-ip 192.168.1.10 --deploy-salt
```

When each team VM is `192.168.<team>.2` instead of the next address in one subnet, pass a pattern. Team1 gets `192.168.1.2`, Team2 gets `192.168.2.2`, and so on:

```sh
sudo python3 bin/generate_blue_teams.py 24 --ip-pattern '192.168.{team_number}.2' --deploy-salt
```

Use only one of `--start-ip` and `--ip-pattern`. The pattern must contain `{team_number}` or `{team_number_padded}`.

Run this on the Salt master. `--deploy-salt` installs the state under
`/srv/salt/practical_exam/`, the generated team pillars under
`/srv/pillar/practical_exam/`, and merges the generated target entries into
`/srv/pillar/top.sls`. It sets the managed directories to `salt:salt` mode
`0750` and the managed files to `salt:salt` mode `0640`, including the two
configured Salt roots. The `salt` user and group must exist, and the command
needs permission to write to both Salt roots.
The roots can be changed with `--salt-state-root` and `--salt-pillar-root`.
Without `--deploy-salt`, the command only writes the private files under
`generated-exam/` as before.

To deploy files already generated in `generated-exam/` without rotating team
passwords or flags, run:

```sh
sudo python3 bin/generate_blue_teams.py --deploy-existing-salt
```

Use `--output-dir` if the existing output is stored elsewhere. Add `--force`
only when you intend to replace files already installed in the Salt roots.
When generating new teams, `--force` also replaces the generated credentials
and flags.

The default template is `configs/competition-ssh-template.yaml`. It keeps the
White and Red teams and clones the selected Blue team as `Team1` through
`Team24`. Each clone gets the next IP (`192.168.1.10`, `.11`, and so on), its
own generated Scoring Engine login, and a unique exam flag. Every service in a
team's template points at that team's VM. Change the template when the checks,
service accounts, or team roles differ for an exam. Use `--source`
to select another YAML template and `--output-dir` to change the output
location.

The output is private under `generated-exam/`:

- `competition.yaml` is the generated Scoring Engine config. It contains only
  SHA-256 hashes of the exam flags; loading it into a new database registers
  those flags for the generated Blue users.
- `blue-team-credentials.csv` contains the generated Blue usernames and
  passwords.
- `salt/pillar/top.sls` targets minions by their `ipv4` grain. Each
  `salt/pillar/practical_exam/teamN.sls` contains only that team's flag.
- `salt/states/practical_exam/install_exam_flag.sls` installs the target
  team's flag at `/tmp/exam-flag.txt` with read-only mode `0444`, so the
  assigned team can submit it from its VM.

The private output directory and secret files receive owner-only POSIX
permissions where supported. Generated output is ignored by Git, and the
generator refuses to overwrite existing output unless `--force` is supplied.
Use `--flag-path` if the VM's Salt-managed token file should be somewhere other
than `/tmp/exam-flag.txt`.

If you did not use `--deploy-salt`, put
`salt/states/practical_exam/install_exam_flag.sls` under the master's
configured state root, put `salt/pillar/practical_exam/` under a configured
pillar root, and merge the entries from `salt/pillar/top.sls` into that root's
pillar top file. The pillar top assigns each team's private flag to its VM.
The state itself is applied directly by name, so no state top file is needed.
After deploying the files, refresh pillar data and apply the state:

```sh
sudo salt-run fileserver.update
sudo salt '*' saltutil.refresh_pillar
sudo salt -C 'G@ipv4:192.168.1.10' state.apply practical_exam.install_exam_flag
```

Replace the sample IP with the VM's address. To apply to all exam VMs in one
command, target their minion IDs or use a compound expression matching the
assigned IPs. The generator deploys only the flag state and team pillars. To
deploy the separate threat state from the repository on the Salt master:

```sh
sudo install -d -o salt -g salt -m 0750 /srv/salt/practical_exam
sudo install -o salt -g salt -m 0640 salt/practical_exam/deploy_threats.sls /srv/salt/practical_exam/deploy_threats.sls
sudo salt-run fileserver.update
sudo salt -C 'G@ipv4:192.168.1.10' state.apply practical_exam.deploy_threats
```

It creates the visible `threatuser` account and starts the Ncat Bash listener
on port 4444. The listener runs as `threatuser` and provides Bash to clients
that can reach the port, so use it only on the isolated competition network.
The threat template's SSH check logs
in as `scoringcheck` and checks whether `threatuser` exists; configure that
account and password on every VM, or edit the service account in the template.
Generated exam flags are registered when the generated
`competition.yaml` is used to initialize the database. To use this config with
a new database, copy it to `bin/competition.yaml` before the initial Compose
setup. Config changes do not modify teams or services in an already initialized
database.

For a live database, the legacy `bin/provision_exam_flags.py` flow remains
available for deliberate flag registration or rotation. Its API flow requires
team IDs and an authenticated White-team account; it is not needed for a new
exam generated from this template.

## Operational notes

- Use one Blue user per team; that account is the identity attached to its flag.
- Keep white-team password authentication enabled for instructors.
- The database revisions include `011_add_exam_participation` and
  `012_current_state_service_scoring`.
- The provisioning API is white-team-only, requires the normal authenticated
  session and CSRF protection, and validates every team before saving.
- Keep the generated `generated-exam/` directory and Salt pillar data private;
  exam flags are bearer login credentials.
