-- secondary-only-ties (absence, actor).
-- Baseline: a tie on a subject rests on at least one primary record (a document at ground_truth
-- tier, or a court docket cited as CL:); the corpus share of ties resting only on secondary
-- records is the baseline, and the rank is by how many such ties a subject carries. One row per
-- subject with at least five sourced ties; score = ties resting only on secondary records. The
-- Lead Radar's records-held ratio as a screen: where the next verification pass pays.
WITH primary_cited AS (
    SELECT DISTINCT es.edge_id
    FROM edge_sources es LEFT JOIN documents d ON d.id = es.source_id
    WHERE d.tier = 'ground_truth' OR es.source_id LIKE 'CL:%'
),
secondary_only AS (
    SELECT e.edge_id, e.source, e.target
    FROM edges_core e
    WHERE e.source_ids <> ''
      AND e.relationship_canonical <> 'NODE_REDIRECT_OF'
      AND e.edge_id NOT IN (SELECT edge_id FROM primary_cited)
),
corpus AS (
    SELECT (SELECT COUNT(*) FROM secondary_only) AS secondary_ties,
           (SELECT COUNT(*) FROM edges_core WHERE source_ids <> '') AS ties
),
per_subject AS (
    SELECT n.id, n.name, n.schema,
           (SELECT COUNT(*) FROM edges_core e
             WHERE (e.source = n.id OR e.target = n.id) AND e.source_ids <> '') AS ties,
           (SELECT COUNT(*) FROM secondary_only s
             WHERE s.source = n.id OR s.target = n.id) AS secondary_ties
    FROM nodes n
    WHERE n.schema IN ('Person', 'Organization')
)
SELECT ps.name AS subject,
       ps.id AS subject_id,
       ps.schema,
       ps.secondary_ties AS score,
       ps.ties,
       ROUND(1.0 * ps.secondary_ties / ps.ties, 2) AS share,
       ROUND(1.0 * c.secondary_ties / c.ties, 2) AS corpus_share
FROM per_subject ps, corpus c
WHERE ps.ties >= 5 AND ps.secondary_ties > 0
ORDER BY score DESC, share DESC, subject
