# Security Policy

## Reporting a Vulnerability

Please do not report security vulnerabilities through public issues. Open a private
security advisory on the repository, or contact the maintainers through the channel
listed in the repository's metadata.

Include: a description of the issue, steps to reproduce, the potential impact, and a
suggested fix if you have one. We aim to acknowledge a report within 72 hours.

## Scope

In scope: everything in this repository — the Python tools under
`skills/pdf-master/scripts/`, the contracts and prompts, the template workspaces and
the documentation.

Out of scope: third-party models, harnesses and browsers; the content of documents a
user produces with the workflow; user-provided source material.

## Security Posture

These properties are part of the design and are covered by tests or checks:

- **Sources are data.** Text extracted by `source_to_md.py` is escaped so it cannot
  forge Markdown structure, links inside documents are never fetched, and an
  instruction found in source material is never a requirement.
- **No network by default.** Tools work offline. The only network access is the
  explicit URL fetch in `source_to_md.py` for an input the user names.
- **Secrets stay in the environment.** Passwords for `--encrypt` come only from
  `PDF_MASTER_OWNER_PASSWORD` / `PDF_MASTER_USER_PASSWORD`; they are never accepted
  on the command line, never printed and never written to `validation/workflow.log`.
- **Local preview only.** `preview_server.py` binds to 127.0.0.1, rejects foreign
  `Host` and `Origin` headers, escapes user-provided text, guards static routes
  against path traversal and requires a per-run token to stop.
- **Paths are contained.** Includes resolve inside `content/_partials`, assets inside
  the project, template registration inside the local library; an output path outside
  the project is refused.
- **Tools do not delete user files.** They overwrite only artifacts they generate.

## Disclosure

We follow responsible disclosure. Once a fix is available, we publish an advisory
crediting the reporter unless they prefer to remain anonymous.
