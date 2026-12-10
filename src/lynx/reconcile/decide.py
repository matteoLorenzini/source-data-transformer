"""Deterministic rules: which candidate is certainly the entity, which ones are worth a review.

A candidate is accepted automatically only when it is the single one of the right kind whose
label or alias equals a name of the entity *and* an independent fact confirms it:

- persons: a birth or death year known on both sides and equal (one year of tolerance);
- places: coordinates known on both sides and closer than ``max_km``.

The other plausible candidates (right kind, not contradicted by the years or the distance) go to
the language model or to the review. ``accept_name_only`` also accepts a single same-name candidate
without confirmation; it is off by default, because at scale homonyms are common.
"""

from __future__ import annotations

from dataclasses import dataclass

from lynx.reconcile.model import APPROVED, PERSON, PROPOSED, Candidate, Decision, Entity, distance_km


@dataclass
class Rules:
    max_km: float = 25.0              # places: same place if closer than this
    year_tolerance: int = 1           # persons: years may differ by this much
    accept_name_only: bool = False    # accept a single same-name candidate without a confirming fact
    max_candidates: int = 8           # plausible candidates kept for the review / the language model


def years_check(entity: Entity, candidate: Candidate, tolerance: int) -> bool | None:
    """True: a year confirms; False: a year contradicts; None: nothing to compare."""

    pairs = [(entity.birth, candidate.birth), (entity.death, candidate.death)]
    compared = [(a, b) for a, b in pairs if a is not None and b is not None]
    if not compared:
        return None
    return all(abs(a - b) <= tolerance for a, b in compared)


def place_check(entity: Entity, candidate: Candidate, max_km: float) -> bool | None:
    """True: close enough to confirm; None: nothing to say; False: far away, another place.

    Between max_km and 4 * max_km the distance neither confirms nor excludes (a city and its
    centroid, a site and its town); for countries and regions it says nothing at all.
    """

    if entity.point is None or candidate.point is None or candidate.is_area:
        return None
    distance = distance_km(entity.point, candidate.point)
    if distance <= max_km:
        return True
    return None if distance <= 4 * max_km else False


def judge(entity: Entity, candidates: list[Candidate], rules: Rules) -> Decision:
    right_kind = [c for c in candidates if (c.is_person if entity.kind == PERSON else c.is_place)]
    keys = entity.keys()
    exact, plausible = [], []
    for candidate in right_kind:
        if entity.kind == PERSON:
            check = years_check(entity, candidate, rules.year_tolerance)
        else:
            check = place_check(entity, candidate, rules.max_km)
        if check is False:
            continue                                   # other years, or far away: another one
        same_name = bool(keys & candidate.keys())
        if same_name:
            exact.append((candidate, check))
        plausible.append(candidate)
    plausible.sort(key=lambda c: (not (keys & c.keys()), c.qid))   # same-name candidates first
    plausible = plausible[:rules.max_candidates]

    confirmed = [c for c, check in exact if check]
    fact = "anni di vita" if entity.kind == PERSON else "coordinate"
    if len(exact) == 1 and confirmed:
        candidate = confirmed[0]
        return Decision(APPROVED, "exact", candidate.qid, dict(candidate.ids), 1.0,
                        f"unico candidato con lo stesso nome, confermato da {fact}", plausible)
    if len(exact) == 1 and rules.accept_name_only:
        candidate = exact[0][0]
        return Decision(APPROVED, "name_only", candidate.qid, dict(candidate.ids), None,
                        "unico candidato con lo stesso nome (accept_name_only)", plausible)
    if len(exact) == 1:
        candidate = exact[0][0]
        return Decision(PROPOSED, "name_only", candidate.qid, dict(candidate.ids), None,
                        f"unico candidato con lo stesso nome, ma senza {fact} che lo confermino", plausible)
    if exact:
        return Decision("", "ambiguous", reason=f"{len(exact)} candidati con lo stesso nome", candidates=plausible)
    if plausible:
        return Decision("", "ambiguous", reason="nessun candidato con lo stesso nome", candidates=plausible)
    return Decision("", "none", reason="nessun candidato")
