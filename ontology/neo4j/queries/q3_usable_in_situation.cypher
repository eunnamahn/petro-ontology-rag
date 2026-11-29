// Q3. Equations usable when the question states a situation: exclude any equation that requires
// a situation class disjoint with the stated one. $stated: class local name, e.g. "TransientFlow"
MATCH (e:Equation)
WHERE NOT EXISTS {
  MATCH (e)-[:requiresSituation]->(req)-[:DISJOINT_WITH]-(stated)
  WHERE stated.uri ENDS WITH '#' + $stated
}
RETURN split(e.uri, '#')[1] AS eq
ORDER BY eq
