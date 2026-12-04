---
number: 5
title: Geometric physics first, pooltool later
status: accepted
date: 2026-12-04
---

# Geometric physics first, pooltool later

## Context and Problem Statement

Given ball positions and an aim direction, the system must predict collisions,
cushion bounces and pocket outcomes. Shot speed and spin cannot be observed before
the shot. Which physics model should the prototype use?

## Decision Drivers

* Speed and spin are unknown in v1.
* The prediction must run every frame within the frame budget.
* Errors should be easy to reason about while tuning the vision pipeline.
* A path to realistic physics later.

## Considered Options

* 2D geometric model in v1, pooltool in a later version
* pooltool from the start
* A custom physics engine with friction and spin

## Decision Outcome

Chosen option: "2D geometric model in v1, pooltool in a later version".

v1: ray cast from the cue ball along the aim, ghost-ball contact point, object ball
leaves along the line of centres, cue ball along the tangent line (stun shot), mirror
reflection at cushions, pocket detection by intersection with pocket mouths, up to N
events (default 3).

Later (milestone M5): [pooltool](https://github.com/ekiefl/pooltool) with assumed or
user-set speed and tip offset.

### Consequences

* Good, because v1 is cheap, deterministic and easy to verify against real shots.
* Good, because it isolates vision errors from physics-model errors.
* Bad, because v1 shows directions, not distances, and ignores throw, spin and
  cushion compression.
* Neutral, because the shot-prediction interface (ADR-0006) is the same for both
  models.

## Pros and Cons of the Options

### pooltool from the start

* Good, because it is realistic and maintained.
* Bad, because it needs speed and spin inputs we cannot observe yet, and adds
  dependency weight early.

### Custom physics engine

* Good, because it can be tailored to our needs.
* Bad, because it reinvents what pooltool already does well.
