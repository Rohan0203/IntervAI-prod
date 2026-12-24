# Claude Code context engineering and team collaboration: research notes

Status: **independent read-only research, retrieved 2026-12-06**. Nothing here is implemented. Project contents were not sent anywhere; only public documentation pages were fetched. Back to the [workplan](./README.md).

Documentation was fetched live from `code.claude.com/docs/en/*.md`, so it describes the **current** docs, not a pinned version. Version numbers below are those the docs themselves state. Re-check them against the installed `claude --version` before relying on a feature.

## Summary

- **CLAUDE.md is context, not enforcement.** It is concatenated into the prompt. Use hooks or permission rules to block actions. [Memory](https://code.claude.com/docs/en/memory)
- **Keep the always-loaded layer small** (under 200 lines per file). Move procedures to skills and path-specific guidance to scoped rules. [Memory](https://code.claude.com/docs/en/memory)
- **Skills and subagents are plain Markdown files with YAML frontmatter**, committed under `.claude/` so the team shares them. [Skills](https://code.claude.com/docs/en/skills), [Subagents](https://code.claude.com/docs/en/sub-agents)
- **Compaction loses detail.** Persistent rules belong in CLAUDE.md, which is re-read from disk. [How it works](https://code.claude.com/docs/en/how-claude-code-works), [Context window](https://code.claude.com/docs/en/context-window)
- **Graph tooling is optional.** The official docs do not require a knowledge graph. The documented ways to reduce file reads are nested CLAUDE.md files, code intelligence (LSP) plugins, and an MCP-exposed code search. [Large codebases](https://code.claude.com/docs/en/large-codebases)

## 1. CLAUDE.md hierarchy and imports

Source: [How Claude remembers your project](https://code.claude.com/docs/en/memory).

| Scope | Location | Shared via |
| - | - | - |
| Managed policy | Windows `C:\Program Files\ClaudeCode\CLAUDE.md`; Linux/WSL `/etc/claude-code/CLAUDE.md`; macOS `/Library/Application Support/ClaudeCode/CLAUDE.md` | Organization |
| User | `~/.claude/CLAUDE.md` | You only |
| Project | `./CLAUDE.md` or `./.claude/CLAUDE.md` | Source control |
| Local | `./CLAUDE.local.md` (gitignore it) | You only |

- **Load order:** the table is listed broadest to most specific. Files in the working directory and every parent load at launch, ordered from the filesystem root down. Files are concatenated, not overridden. Subdirectory files load on demand when Claude reads, writes or edits a file there.
- **Imports:** `@path/to/file` expands the imported file into context. Relative paths resolve from the importing file. Recursion is limited to four hops. Code spans and fenced blocks are skipped. Paths with spaces need backslash escapes. Imports outside the working directory trigger a one-time approval dialog for project files.
- **Imports do not save context.** The docs say imported files load together with the importing CLAUDE.md. Imports help organization only.
- **Block-level HTML comments** are stripped before injection, so they can hold maintainer notes at no token cost.
- **`.claude/rules/*.md`:** one topic per file. Rules without `paths` frontmatter load at launch. Rules with `paths:` globs load when matching files are read or edited. `paths` is the only frontmatter field Claude Code reads.
- **Monorepos:** `claudeMdExcludes` skips other teams' files. `--add-dir` does not load CLAUDE.md from extra directories unless `CLAUDE_CODE_ADDITIONAL_DIRECTORIES_CLAUDE_MD=1`.
- **`AGENTS.md`:** Claude can read it in place of CLAUDE.md. See the memory page for when it loads alongside.
- **Maintenance:** `/init` generates a starter file. `/doctor prompt-audit` flags stale or conflicting instructions and needs v2.1.283 or later.
- **Auto memory** (Claude-written notes, `MEMORY.md`) loads the first 200 lines or 25 KB per session. It is scoped per repository and shared across worktrees. It is separate from the team-authored CLAUDE.md.

**Team convention to adopt (our recommendation, not from the docs):** commit the root CLAUDE.md and `.claude/rules/`, and gitignore `CLAUDE.local.md`. For personal preferences shared across worktrees, import a home-directory file, because a gitignored `CLAUDE.local.md` exists only in the worktree that created it. [Memory](https://code.claude.com/docs/en/memory)

## 2. Skills

Source: [Extend Claude with skills](https://code.claude.com/docs/en/skills).

- **Format:** `<skill-name>/SKILL.md` with YAML frontmatter, then Markdown instructions. Supporting files may sit beside it. Skills follow the open [Agent Skills](https://agentskills.io) standard, with Claude Code extensions. `.claude/commands/*.md` is the older format and still works.
- **Locations:** enterprise (managed settings), personal `~/.claude/skills/`, project `.claude/skills/`, nested `<subdir>/.claude/skills/`, plugin, and claude.ai-synced.
- **Frontmatter fields documented:** `name`, `description` (recommended), `when_to_use`, `disable-model-invocation`, `user-invocable`, `allowed-tools`, `disallowed-tools`, `model`, `effort`, `context: fork`, `agent`, `background`, `paths`, `metadata`, `compatibility`. The combined `description` and `when_to_use` text is truncated at 1,536 characters.
- **Loading:** descriptions load at session start. The body loads only when the skill is invoked, either by Claude or by you with `/name`.
- **Invocation control:** `disable-model-invocation: true` blocks automatic use, which suits side-effect workflows such as deploys. `user-invocable: false` hides the skill from the `/` menu so only Claude uses it.
- **Permissions:** `allowed-tools` pre-approves tools only while the skill is active. It does not apply when the organization sets `allowManagedPermissionRulesOnly`. Deny rules still take precedence (see section 4).
- **Worktrees:** on v2.1.277 or later, a linked worktree with no `.claude/skills` loads the main checkout's project skills.
- **Version/portability caveat:** the Skills API and claude.ai uploads validate only the standard fields (`name`, `description`, `license`, `compatibility`, `metadata`, `allowed-tools`). Claude-Code-only fields cause an "unexpected key" error there. Skills from MCP servers have `hooks`, `model`, `context`, `paths` and similar fields ignored.

## 3. Subagents

Source: [Create custom subagents](https://code.claude.com/docs/en/sub-agents).

- **Format:** Markdown with YAML frontmatter in `.claude/agents/` (project) or `~/.claude/agents/` (user). The body is the system prompt. Project agents are discovered by walking up from the working directory, and the closest definition wins on a name clash. Managed settings and `--agents` outrank both.
- **Fields documented:** `name` and `description` (required); `tools`, `disallowedTools`, `model`, `permissionMode`, `maxTurns`, `skills` (preloads full skill content), `mcpServers`, `hooks`, `memory` (`user`/`project`/`local`), `background`, `effort`, `isolation: worktree`.
- **Plugin subagents ignore** `hooks`, `mcpServers` and `permissionMode` for security. Copy the file into `.claude/agents/` if you need them.
- **Context benefit:** each subagent has its own context window and returns a summary, which keeps search output out of the main thread. Subagents run under your permission rules and count toward usage limits.
- **Cost of descriptions:** non-built-in agent descriptions over 15,000 tokens combined trigger a startup warning.
- **Built-ins:** Explore and Plan are read-only and start **without** your CLAUDE.md and the git status snapshot.
- **Version caveats:** `/agents` is an interactive wizard only through v2.1.197. From later versions it prints a reminder to edit the files directly. The `maxTurns` partial-result marking needs v2.1.246 or later. `CLAUDE_CODE_DISABLE_EXPLORE_PLAN_AGENTS` needs v2.1.198 or later.

## 4. Permissions

Source: [Permissions](https://code.claude.com/docs/en/permissions).

- Rules are evaluated **deny, then ask, then allow**. The first match wins, and specificity does not change the order. An allow rule cannot carve an exception out of a deny rule.
- The docs state Bash deny and ask rules match the command text as written and are not a security boundary around the program.
- Project permissions go in `.claude/settings.json` (shared), personal ones in `.claude/settings.local.json` (gitignored), and managed policy sits above them. See the [settings precedence](https://code.claude.com/docs/en/settings) section for the exact order.
- Approving "don't ask again" saves a rule to `.claude/settings.local.json` at the repository root, resolved through worktrees to the main checkout.

## 5. Context compaction

Sources: [How Claude Code works](https://code.claude.com/docs/en/how-claude-code-works), [Context window](https://code.claude.com/docs/en/context-window).

- Auto-compaction summarizes the conversation near the window limit. The docs say early detailed instructions may be lost and tell you to put persistent rules in CLAUDE.md.
- Control it with a "Compact Instructions" section in CLAUDE.md or `/compact focus on ...`.

| After compaction | Behavior |
| - | - |
| Root CLAUDE.md and unscoped rules | Re-injected from disk |
| Skill descriptions | Re-injected (needs v2.1.304 or later) |
| Invoked skill bodies | Re-injected, 5,000 tokens each, 25,000 total, oldest dropped first. Put key instructions at the top of `SKILL.md`. |
| Nested CLAUDE.md and path-scoped rules | Summarized away. Nested files reload on demand when a file in their directory is read again. If a rule must persist, remove `paths:` or move it to the root file. |
| Recently read files | Up to five re-read. Files over 5,000 tokens return as path references only. |
| SessionStart hooks matching `compact` | Run again and their output is added |

Repeated refill after compaction stops with a "thrashing" error rather than looping.

## 6. Worktrees, agent teams and parallel work

- **Worktrees** ([docs](https://code.claude.com/docs/en/worktrees)): `claude --worktree <name>` creates `.claude/worktrees/<name>/` on a new branch `worktree-<name>`. Add `.claude/worktrees/` to `.gitignore`. A worktree is a fresh checkout, so gitignored files such as `.env` are not copied unless listed in `.worktreeinclude`. Subagents can use `isolation: worktree`. Path-scoped rules for a sibling worktree load only if the session starts there or uses `/cd`.
- **Agent teams** ([docs](https://code.claude.com/docs/en/agent-teams)): **experimental and disabled by default**. Enable with `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1`. A lead coordinates teammates, each with its own context window and a shared task list. The docs list known limitations around session resumption, task coordination and shutdown, and warn of higher token use. They recommend a single session or subagents for sequential, same-file or dependency-heavy work.
- **Alternatives** named in the docs: [background agents](https://code.claude.com/docs/en/agent-view) and [cross-session messaging](https://code.claude.com/docs/en/cross-session-messaging). We did not read those pages in detail.
- **Fit for this project:** the [workplan](./README.md) says to avoid premature multi-agent systems and work one ticket at a time. Agent teams are not needed for that workflow.

## 7. Graph-based approaches

### What the official sources say

- **Claude Code's own mechanism** is an agentic loop (gather context, act, verify) that uses tools to search and read files. The harness manages the context window. [How it works](https://code.claude.com/docs/en/how-claude-code-works)
- **Documented ways to reduce reads in large repos** ([Large codebases](https://code.claude.com/docs/en/large-codebases)):
  - layered CLAUDE.md files;
  - `claudeMdExcludes` and `Read` deny rules;
  - **code intelligence plugins** that connect a language server (LSP) for go-to-definition, find-references and type errors ([plugin page](https://code.claude.com/docs/en/plugins/code-intelligence));
  - exposing an existing code search or RAG index as an **MCP tool** if the organization already runs one.
- **Dependency graphs:** LSP symbol navigation is the documented, symbol-level equivalent for a single language. We found no Anthropic page that documents a dependency-graph feature, so any extra graph builds on top as an MCP tool.
- **Knowledge-graph memory:** the reference MCP server [`@modelcontextprotocol/server-memory`](https://github.com/modelcontextprotocol/servers/tree/main/src/memory) is described by its README as "a basic implementation of persistent memory using a local knowledge graph" (entities, relations, observations). It is a reference example, not a Claude Code feature. Claude's built-in auto memory is Markdown (`MEMORY.md`), not a graph.
- **LangGraph** ([overview](https://docs.langchain.com/oss/python/langgraph/overview)) describes itself as an orchestration runtime: durable execution, streaming, human-in-the-loop and persistence for long-running stateful workflows. It "does not abstract prompts or force a fixed agent architecture."

### What graphs can and cannot do (our synthesis, not stated by Anthropic)

| Approach | Can plausibly help | Cannot or does not |
| - | - | - |
| Dependency or call graph (LSP, static analysis) | Finds callers and impacted files precisely, so fewer file reads | Does not capture intent, conventions or decisions. Needs language-specific tooling. |
| Knowledge graph memory (MCP) | Stores durable entities and relations, queried on demand | Is not loaded automatically. Stale facts must be maintained. Claude must choose to call it. Unmeasured benefit in this repo. |
| LangGraph | Explicit control flow, checkpointing and human-in-the-loop for **our own application's** agents | It is not a context store and does not change how Claude Code loads context. It is a different layer from this note's subject. |

These rows are inference from the cited descriptions. We did not find, and did not run, any benchmark showing a graph improves outcomes for Claude Code.

## 8. Recommended minimal setup (hypothesis)

1. A short root `CLAUDE.md` (commands, structure, the working agreement from the [README](./README.md)); `.claude/rules/` for path-scoped guidance.
2. Skills for repeatable procedures, for example the ticket review in [TICKET-REVIEW-TEMPLATE.md](./TICKET-REVIEW-TEMPLATE.md); `disable-model-invocation: true` for anything with side effects.
3. A read-only reviewer subagent with an explicit `tools` list, if a review step proves useful.
4. Hooks or deny rules for anything that must be enforced.
5. Revisit an LSP plugin or MCP code search only if file reading becomes a measured bottleneck. Skip agent teams and graph memory until a concrete need appears.

## Gaps and inaccessible sources

- **Not read in full:** every page was fetched as Markdown and searched for specific sections. Pages on `hooks`, `settings`, `mcp`, `agent-view`, `cross-session-messaging` and `model-config` were not read in depth.
- **Inaccessible or not found:** the old LangGraph URL `langchain-ai.github.io/langgraph/concepts/low_level/` returned only about 550 bytes, which looks like a redirect stub, so we used the `docs.langchain.com` overview. No official Anthropic documentation for a graph-based context feature was found. That is a search result, not proof that none exists.
- **Versions:** the docs refer to v2.1.x features and model names (for example "Fable") that we did not verify against an installed client. The exact settings precedence order was not extracted.
- **Unmeasured:** no claim here has been tested in this repository.