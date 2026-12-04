-- the-interval (population-structure, actor).
-- Baseline: a private dated act (a stake taken or changed, a company formed, a gift, a payment, a
-- transaction) falls on no particular date against the public acts of the same person or firm (an
-- appointment, a nomination, a pardon, an award, a contract, a post taken up). Pairs inside 90 days
-- are the candidates, ranked by the days between them; the pattern library's entry "the interval"
-- names the kill check (the filer's own cadence, or the order inverts).
-- Reads dated_facts and node_timeline, day grain only: a month or a year gives no count of days,
-- and a date the reader could not parse is in dated_facts with grain 'unread' and is not here.
-- The subject of a public act is the appointee, the pardoned or the awardee when that end of the
-- edge is the target (X APPOINTED person, X PARDONED person, X AWARDED_TO firm) and the source
-- otherwise (person HOLDS_POSITION, person NOMINATED_TO); a contract gives a row to each party.
-- A post or an appointment at an organization the subject owns, founded, controls or incorporated
-- is no public act: forming a company and becoming its officer is one occasion.
-- The private act is the subject's own, or one an organization the subject owns, holds an interest
-- in, founded, controls or incorporated did itself (`via` names it); a co-owner's stake in that
-- organization is the co-owner's act and gives no row. A post held at an organization is not
-- control here, so a board member's company is not the board member's act. A formation held both
-- as an INCORPORATED_BY edge and as the node's own date is one row, by the edge.
-- days = public day minus private day (positive: the private act came first). score = 91 - |days|.
-- A row is two dated records side by side. Nothing in it says one caused the other.
-- Rules three, four and five above came from reading the first live run (2026-10-05, 75 rows).
WITH controls AS (
    SELECT source AS owner_id, target AS held_id
    FROM edges_core
    WHERE relationship_canonical IN ('OWNS', 'HOLDS_INTEREST_IN', 'FOUNDED', 'CONTROLS')
    UNION
    SELECT target, source
    FROM edges_core
    WHERE relationship_canonical = 'INCORPORATED_BY'
),
public_any AS (
    SELECT f.fact_id, f.day, f.verb, f.ref_id, f.tier, f.source_ids,
           CASE WHEN (f.verb = 'APPOINTED' AND t.schema = 'Person')
                  OR (f.verb IN ('PARDONED', 'AWARDED_TO') AND t.schema IN ('Person', 'Organization'))
                THEN f.object_id ELSE f.subject_id END AS actor_id,
           CASE WHEN (f.verb = 'APPOINTED' AND t.schema = 'Person')
                  OR (f.verb IN ('PARDONED', 'AWARDED_TO') AND t.schema IN ('Person', 'Organization'))
                THEN f.subject_id ELSE f.object_id END AS with_id
    FROM dated_facts f
    LEFT JOIN nodes t ON t.id = f.object_id
    WHERE f.kind = 'start' AND f.grain = 'day' AND f.ref_table = 'edges_core'
      AND f.verb IN ('APPOINTED', 'NOMINATED_TO', 'PARDONED', 'AWARDED_TO', 'HOLDS_POSITION', 'HELD_POSITION_AT')
    UNION ALL
    SELECT t.fact_id, t.day, t.verb, t.ref_id, t.tier, t.source_ids, t.node_id, t.other_id
    FROM node_timeline t
    WHERE t.kind = 'start' AND t.grain = 'day' AND t.ref_table = 'edges_core' AND t.verb = 'CONTRACTED_WITH'
),
public_act AS (
    SELECT p.*
    FROM public_any p
    WHERE NOT EXISTS (SELECT 1 FROM controls c WHERE c.owner_id = p.actor_id AND c.held_id = p.with_id)
),
private_touch AS (
    SELECT t.node_id, t.other_id, t.side, t.fact_id, t.day, t.verb, t.ref_id, t.tier, t.source_ids
    FROM node_timeline t
    WHERE t.grain = 'day'
      AND ((t.kind = 'start' AND t.ref_table = 'edges_core'
            AND t.verb IN ('OWNS', 'HOLDS_INTEREST_IN', 'FOUNDED', 'INCORPORATED_BY', 'DONATED_TO', 'FUNDED',
                           'CONTRIBUTED_TO', 'TRANSACTED_WITH', 'DIVESTED_TO'))
           OR (t.kind = 'node_date' AND t.verb = 'INCORPORATED'))
),
candidate AS (
    -- the subject's own private act
    SELECT p.actor_id, '' AS via_id, p.with_id AS public_with_id, pr.other_id AS private_with_id,
           p.fact_id AS public_fact, p.day AS public_day, p.verb AS public_verb, p.ref_id AS public_ref,
           p.tier AS public_tier, p.source_ids AS public_sources,
           pr.fact_id AS private_fact, pr.day AS private_day, pr.verb AS private_verb, pr.ref_id AS private_ref,
           pr.tier AS private_tier, pr.source_ids AS private_sources
    FROM public_act p
    JOIN private_touch pr ON pr.node_id = p.actor_id
    UNION ALL
    -- an act done by an organization the subject owns, founded, controls or incorporated
    SELECT p.actor_id, c.held_id, p.with_id, pr.other_id,
           p.fact_id, p.day, p.verb, p.ref_id, p.tier, p.source_ids,
           pr.fact_id, pr.day, pr.verb, pr.ref_id, pr.tier, pr.source_ids
    FROM public_act p
    JOIN controls c ON c.owner_id = p.actor_id
    JOIN private_touch pr ON pr.node_id = c.held_id AND pr.side = 'subject'
    WHERE pr.other_id <> p.actor_id
      AND NOT (pr.verb = 'INCORPORATED'
               AND EXISTS (SELECT 1 FROM private_touch d
                           WHERE d.node_id = p.actor_id AND d.other_id = c.held_id AND d.day = pr.day))
),
pair AS (
    SELECT actor_id, MIN(via_id) AS via_id, public_with_id, private_with_id,
           public_fact, public_day, public_verb, public_ref, public_tier, public_sources,
           private_fact, private_day, private_verb, private_ref, private_tier, private_sources,
           CAST(julianday(public_day) - julianday(private_day) AS INTEGER) AS days
    FROM candidate
    GROUP BY actor_id, public_fact, private_fact
)
SELECT a.name AS actor,
       x.actor_id,
       91 - abs(x.days) AS score,
       x.days,
       x.private_day,
       x.private_verb,
       COALESCE(pw.name, '') AS private_with,
       x.private_ref,
       x.private_tier,
       x.public_day,
       x.public_verb,
       COALESCE(uw.name, '') AS public_with,
       x.public_ref,
       x.public_tier,
       COALESCE(v.name, '') AS via,
       -- char(59) is the semicolon source_ids are joined by; the registry refuses a literal one in a screen
       trim(x.private_sources || char(59) || x.public_sources, char(59)) AS sources
FROM pair x
JOIN nodes a ON a.id = x.actor_id
LEFT JOIN nodes pw ON pw.id = x.private_with_id
LEFT JOIN nodes uw ON uw.id = x.public_with_id
LEFT JOIN nodes v ON v.id = x.via_id
WHERE abs(x.days) <= 90
  AND a.schema IN ('Person', 'Organization')
  AND a.status <> 'redirect'
ORDER BY score DESC, x.public_day DESC, x.actor_id, x.private_ref
