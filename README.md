# meta-api-safe-ops

How to read and change a Meta ad account through the API without mistakes: bulk report jobs, budget units, ROAS floor scaling, error codes, and a change script that does a dry run, checks the live value, applies and reads back.

A Claude Code skill. It is part of [cosmisk-skills](https://github.com/vishant-art/cosmisk-skills), a set of skills for running Meta ads for D2C brands. The lessons come from Smashed, our performance marketing agency. Published by [Cosmisk](https://cosmisk.com).

## Install

```bash
git clone https://github.com/vishant-art/meta-api-safe-ops ~/.claude/skills/meta-api-safe-ops
```

Start a new Claude Code session and the skill loads. To use it in one project only, clone it into that project's `.claude/skills/` folder.

## Needs

- Python 3 (standard library only) for both scripts.
- A Meta Marketing API access token in the env var `META_ACCESS_TOKEN` (never in a file): `ads_read` to pull, `ads_management` to change budgets or status. Both scripts stop with a clear error if it is not set.
- `META_API_VERSION` set to a current version from Meta's Marketing API changelog (for example `v24.0`). The scripts fall back to `v21.0`, which Meta may have retired by the time you read this.
- `dig` (built into macOS and most Linux) for the DNS check.

## First run

```bash
cd ~/.claude/skills/meta-api-safe-ops
python3 scripts/pull_insights.py --help
python3 scripts/apply_changes.py --help
```

You should see the options for each script: `--account`, `--days`, `--since`, `--prefix`, `--parts` for the pull, and `--account`, `--plan`, `--go` for changes. Without `--go`, `apply_changes.py` only reads live values and prints `DRY RUN` lines; it never writes. Then set your token and run the pull on your own account as shown in SKILL.md step 2. In Claude Code, say "pull my Meta ad set numbers for the last 8 days with async jobs".

## Inside

- `SKILL.md`: the method and the rules, with the reason for each.
- `scripts/`: helper scripts. Run any of them with `--help` first.

## Use with care

Read the rules in SKILL.md before letting Claude change a live ad account. Start with dry runs and check every change it reports. Example numbers are labelled as examples. Nothing here promises a result.

## Licence

MIT. See [LICENSE](LICENSE).
