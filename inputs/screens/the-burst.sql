-- the-burst (self-over-time, actor).
-- Baseline: a person's or an organization's dated records arrive at that subject's own monthly rate,
-- its records over the months from its first dated record to its last. A calendar month holding at
-- least three records and at least three times that rate is the candidate; the pattern library's
-- entry "the burst" names the kill check (an administrative cause: a filing season, a law change,
-- one occasion entered as several edges, a hydration job that dated a batch to one filing date).
-- Reads node_timeline at day and month grain; a year-only date would pile into January and is left
-- out, and an unread date is in dated_facts with grain 'unread' and is not here. A record counts
-- for both of its endpoints. The burst month is inside the rate it is measured against, so the
-- score is the lower bound of the break. A subject whose records span fewer than six months has no
-- history to break and gives no row.
-- score = records in the month over the subject's monthly rate. first_day is the lead.
WITH fact AS (
    SELECT t.node_id, t.fact_id, t.day, t.grain, substr(t.day, 1, 7) AS month, t.verb, t.ref_id
    FROM node_timeline t
    JOIN nodes n ON n.id = t.node_id
    WHERE t.grain IN ('day', 'month')
      AND t.verb <> 'NODE_REDIRECT_OF'
      AND n.schema IN ('Person', 'Organization')
      AND n.status <> 'redirect'
),
per_node AS (
    SELECT node_id,
           COUNT(DISTINCT fact_id) AS total_records,
           (CAST(substr(MAX(month), 1, 4) AS INTEGER) - CAST(substr(MIN(month), 1, 4) AS INTEGER)) * 12
             + CAST(substr(MAX(month), 6, 2) AS INTEGER) - CAST(substr(MIN(month), 6, 2) AS INTEGER) + 1 AS span_months
    FROM fact
    GROUP BY node_id
),
per_month AS (
    SELECT node_id, month,
           COUNT(DISTINCT fact_id) AS records,
           COUNT(DISTINCT CASE WHEN grain = 'day' THEN day END) AS distinct_days,
           MIN(day) AS first_day,
           GROUP_CONCAT(DISTINCT verb) AS verbs,
           GROUP_CONCAT(DISTINCT ref_id) AS refs
    FROM fact
    GROUP BY node_id, month
)
SELECT n.name AS subject,
       m.node_id AS subject_id,
       ROUND(m.records * 1.0 * p.span_months / p.total_records, 1) AS score,
       m.month,
       m.records,
       m.distinct_days,
       m.first_day,
       p.total_records,
       p.span_months,
       ROUND(p.total_records * 1.0 / p.span_months, 2) AS monthly_rate,
       m.verbs,
       m.refs
FROM per_month m
JOIN per_node p ON p.node_id = m.node_id
JOIN nodes n ON n.id = m.node_id
WHERE m.records >= 3
  AND p.span_months >= 6
  AND m.records * p.span_months >= 3 * p.total_records
ORDER BY score DESC, m.records DESC, m.month DESC, m.node_id
