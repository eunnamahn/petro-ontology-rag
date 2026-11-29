// Q2. A term from the question (any synonym, Korean or English) -> equations that compute it.
// $term: e.g. "생산지수", "PI", "oil rate"
MATCH (v:Variable)
WHERE any(l IN coalesce(v.prefLabel, []) + coalesce(v.altLabel, []) WHERE toLower(l) = toLower($term))
MATCH (e:Equation)-[:hasOutputVariable]->(v)
RETURN split(e.uri, '#')[1] AS eq, v.symbol AS output
ORDER BY eq
