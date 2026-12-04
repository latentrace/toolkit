-- tier-outranks-record (data-vs-law, structure).
-- Baseline: the tier ladder: an edge at ground_truth cites at least one primary record
-- (a ground_truth document or a CL: docket), and every edge carries source_ids or a derivation
-- marker; the expected count is zero. One row per candidate breach with its reason; score is 1
-- so the shortlist is the count. An attribution edge (X published Y) legitimately rests on the
-- article it attributes, so each row is read before anything is called a breach, and any fix
-- runs through the mutation gate, never from here.
WITH primary_cited AS (
    SELECT DISTINCT es.edge_id
    FROM edge_sources es LEFT JOIN documents d ON d.id = es.source_id
    WHERE d.tier = 'ground_truth' OR es.source_id LIKE 'CL:%'
),
derivation_markers AS (
    SELECT 'derived' AS m UNION ALL SELECT 'derived_from_deal' UNION ALL SELECT 'dedup_pass'
    UNION ALL SELECT 'entity_resolution' UNION ALL SELECT 'manual_dedup'
    UNION ALL SELECT 'dedup_correction'
)
SELECT e.edge_id,
       e.relationship_canonical AS verb,
       s.name AS source_name,
       t.name AS target_name,
       e.tier,
       e.extraction_method,
       e.source_ids,
       CASE WHEN e.source_ids = '' THEN 'no source_ids and no derivation marker'
            ELSE 'ground_truth with no primary record cited' END AS reason,
       1 AS score
FROM edges_core e
LEFT JOIN nodes s ON s.id = e.source
LEFT JOIN nodes t ON t.id = e.target
WHERE e.relationship_canonical <> 'NODE_REDIRECT_OF'
  AND (
        (e.tier = 'ground_truth' AND e.source_ids <> ''
         AND e.edge_id NOT IN (SELECT edge_id FROM primary_cited))
     OR (e.source_ids = ''
         AND e.extraction_method NOT IN (SELECT m FROM derivation_markers))
      )
ORDER BY reason, e.tier, e.edge_id
