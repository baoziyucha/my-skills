---
name: git-commit-organizer
description: Analyze the current git working tree, separate staged and unstaged changes, group modifications into logical commits, and propose concise Conventional Commit style messages. Use when users ask to “按照 commit 整理未提交的变更”, “帮我拆 commit”, “整理暂存区”, “给 commit message”, “按功能拆分改动”, or want a commit plan before staging or committing.
---

# Git Commit Organizer

Inspect the current repository state and turn raw diffs into a practical commit plan. Keep the result action-oriented: identify which files belong together, explain the grouping briefly, and provide exact `type(scope): subject` titles.

## Workflow

1. Read the working tree state first:

```bash
git status --short
git diff --stat
git diff --cached --stat
```

2. Inspect diffs only for changed files. Prefer targeted diffs such as:

```bash
git diff -- <file...>
git diff --cached -- <file...>
```

3. Separate staged and unstaged changes before grouping. Treat them as independent candidate commits unless the diffs clearly belong to the same intent.

4. Group changes by engineering intent, not by directory alone. Prefer these buckets:
- feature behavior
- bug fix
- refactor or cleanup
- repo or tooling housekeeping
- debug-only or temporary adjustments that should stay isolated

5. Split mixed files by hunk when needed. If one file contains unrelated changes, call that out explicitly instead of forcing a single commit.

6. Align commit wording with recent history only when it improves consistency. If the repository has no clear standard, default to Conventional Commits.

## Commit Title Rules

- Use `type(scope): subject`.
- Prefer `feat`, `fix`, `refactor`, `chore`, `docs`, `test`, `perf`.
- Keep `scope` short and module-oriented, such as `dashboard`, `workflow`, `repo`, `suite`.
- Keep `subject` specific and outcome-focused.
- Write the subject in the user's language unless the repository clearly uses another language.
- Do not end the subject with punctuation.

Examples:

- `feat(suite): 文献结果消费兼容新协议并增强元数据处理`
- `fix(dashboard): 修正用户营收饼图字段兼容逻辑`
- `refactor(workflow): 收敛设计器调试接口暴露逻辑`
- `chore(repo): 清理本地规则文件并补充忽略项`

## Output Contract

When the user asks for commit organization, return:

1. A short statement on how many logical commits the current changes should become.
2. A numbered list with one proposed commit per item.
3. For each item, provide:
- the proposed commit title
- the files that belong in that commit
- one short rationale
4. Mention staged vs unstaged status when it matters.
5. Suggest exact staging commands only if the user asks for execution help or the split requires hunk staging.

Use this shape:

```md
建议拆成 2 个 commit。

1. `feat(scope): 标题`
   包含: `path/a`, `path/b`
   原因: 一句话说明这组改动的共同意图。

2. `chore(scope): 标题`
   包含: `path/c`
   原因: 一句话说明为什么应独立提交。
```

## Guardrails

- Do not commit, amend, reset, or discard changes unless the user explicitly asks.
- Do not merge unrelated cleanup into a feature commit for convenience.
- Do not assume deleted local config or ignore-file changes belong to product code changes.
- Flag uncertainty when a file appears to contain multiple intents and recommend hunk-based staging.
