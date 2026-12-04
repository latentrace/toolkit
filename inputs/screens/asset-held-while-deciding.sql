-- asset-held-while-deciding (outlier-vs-peers, actor).
-- Baseline: a person who holds or held a position at a public body holds no interest in an
-- organization that contracts with a public body; the expected count is zero, and the rank is
-- by how many such pairs the records show. One row per person; score = distinct contract edges
-- reached through the person's holdings, following UNDERLYING_ASSET_OF in the leaf layer up to
-- two hops (an instrument held, the fund it is an interest in, the fund's portfolio company).
-- The drill (not this SQL) checks whether the body is the person's own (same_body), whether a
-- recusal is on file, and the dates.
WITH RECURSIVE public_bodies AS (
    SELECT id FROM nodes
    WHERE classification IN ('gov_entity', 'foreign_gov_entity')
       OR subtype_legacy IN ('govt_office', 'govt_department', 'govt_program')
),
officials AS (
    SELECT DISTINCT e.source AS person_id, e.target AS body_id
    FROM edges_core e JOIN public_bodies b ON b.id = e.target
    WHERE e.relationship_canonical IN ('HOLDS_POSITION', 'HELD_POSITION_AT')
),
holdings AS (
    SELECT e.source AS person_id, e.target AS asset_id, e.edge_id AS holding_edge
    FROM edges_core e
    WHERE e.relationship_canonical IN ('HOLDS_ASSET', 'SPOUSE_HOLDS_ASSET', 'HOLDS_INTEREST_IN',
                                       'FORMER_BENEFICIAL_OWNER', 'OWNS')
),
held_orgs AS (
    SELECT h.person_id, h.holding_edge, h.asset_id AS org_id, 0 AS depth FROM holdings h
    UNION ALL
    SELECT ho.person_id, ho.holding_edge, l.target, ho.depth + 1
    FROM held_orgs ho JOIN edges_leaf l ON l.source = ho.org_id
    WHERE l.relationship_canonical = 'UNDERLYING_ASSET_OF' AND ho.depth < 2
),
contracts AS (
    SELECT e.source AS org_id, e.target AS body_id, e.edge_id AS contract_edge
    FROM edges_core e JOIN public_bodies b ON b.id = e.target
    WHERE e.relationship_canonical IN ('CONTRACTED_WITH', 'HAS_AGREEMENT_WITH')
)
SELECT p.name AS person,
       p.id AS person_id,
       COUNT(DISTINCT c.contract_edge) AS score,
       COUNT(DISTINCT ho.org_id) AS contracting_orgs,
       SUM(CASE WHEN c.body_id = off.body_id THEN 1 ELSE 0 END) AS same_body,
       GROUP_CONCAT(DISTINCT o.name) AS organizations,
       GROUP_CONCAT(DISTINCT ho.holding_edge) AS holding_edges,
       GROUP_CONCAT(DISTINCT c.contract_edge) AS contract_edges
FROM officials off
JOIN nodes p ON p.id = off.person_id AND p.schema = 'Person'
JOIN held_orgs ho ON ho.person_id = off.person_id
JOIN contracts c ON c.org_id = ho.org_id
JOIN nodes o ON o.id = ho.org_id
GROUP BY p.id
ORDER BY score DESC, same_body DESC, person
