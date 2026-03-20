# my-skills

Shared Codex skills.

## Included skills

- codex-workspace-switcher
- doc
- git-commit-organizer
- pdf
- playwright

## Install

Install one skill:

```bash
python3 ~/.codex/skills/.system/skill-installer/scripts/install-skill-from-github.py \
  --repo baoziyucha/my-skills \
  --path skills/doc
```

Install multiple skills:

```bash
python3 ~/.codex/skills/.system/skill-installer/scripts/install-skill-from-github.py \
  --repo baoziyucha/my-skills \
  --path skills/doc skills/pdf skills/playwright
```

After installation, restart Codex to pick up new skills.
