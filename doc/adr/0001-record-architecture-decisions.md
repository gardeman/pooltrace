---
number: 1
title: Record architecture decisions
status: accepted
date: 2026-12-04
---

# Record architecture decisions

## Context and Problem Statement

We need to record the architecturally significant decisions made on this project:
what was decided, why, and which alternatives were rejected. Without a record, that
reasoning lives only in people's heads and in chat history, and it is lost or
re-argued later. How should we capture these decisions?

## Decision Drivers

* Decisions and their rationale should live next to the code, under version control,
  and be reviewed like code.
* Each record should be quick to write, so that people actually write them.
* The format should make considered options and trade-offs explicit, not only the
  outcome.
* Tooling should exist for creating, listing, linking and superseding records.

## Considered Options

* ADRs in MADR format, managed with the `adrs` CLI
* ADRs in Michael Nygard's original format
* No formal records (rely on commit messages, PR descriptions and wiki pages)

## Decision Outcome

Chosen option: "ADRs in MADR format, managed with the `adrs` CLI", because it keeps
decisions versioned alongside the code and its structure records the options we
considered and their pros and cons, not only the final choice.

ADRs live in `doc/adr/`, numbered sequentially (`NNNN-title-with-dashes.md`), and
follow [MADR 4.0.0](https://adr.github.io/madr/). `adrs.toml` at the repository root
sets `madr` as the default template, so `adrs new "Title"` creates a MADR record.

### Consequences

* Good, because the reasoning behind decisions is discoverable and reviewable in the
  repository.
* Good, because MADR's "Considered Options" and "Pros and Cons" sections make
  rejected alternatives explicit, which prevents re-litigating settled questions.
* Good, because `adrs` handles numbering, linking and superseding, and stays
  compatible with adr-tools repositories.
* Bad, because writing an ADR adds some overhead to significant changes.
* Neutral, because ADRs are immutable once accepted: a changed decision gets a new ADR
  that supersedes the old one (`adrs new --supersedes N "New decision"`).

### Confirmation

Architecturally significant changes are accompanied by a new ADR, checked during code
review. `adrs doctor` checks the health of the ADR directory.

## Pros and Cons of the Options

### ADRs in MADR format, managed with the `adrs` CLI

* Good, because it has a structured template with explicit decision drivers,
  options, and pros and cons.
* Good, because it is a widely used, maintained format with optional sections, so
  small decisions can stay short.
* Bad, because the template is longer than Nygard's.

### ADRs in Michael Nygard's original format

* Good, because it is very short (Context, Decision, Status, Consequences).
* Bad, because it has no dedicated place for the alternatives considered.

### No formal records

* Good, because it has no process overhead.
* Bad, because rationale is scattered across commits, PRs and chat, and is hard to
  find or is lost.

## More Information

* [MADR](https://adr.github.io/madr/)
* [Documenting Architecture Decisions](https://www.cognitect.com/blog/2011/11/15/documenting-architecture-decisions)
  by Michael Nygard
* [adrs](https://github.com/joshrotenberg/adrs), the CLI used to manage these records
