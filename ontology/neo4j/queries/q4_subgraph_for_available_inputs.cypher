// Q4. GraphRAG seed: equations whose inputs are all available in the question, with the
// situations they require and their source, as the evidence subgraph handed to the agent.
// $available: list of symbols, e.g. ["q", "pe", "pwf"]
MATCH (e:Equation)
WHERE all(sym IN [(e)-[:hasInputVariable]->(x) | x.symbol] WHERE sym IN $available)
OPTIONAL MATCH (e)-[:requiresSituation]->(s)
OPTIONAL MATCH (e)-[:wasDerivedFrom]->(src)
RETURN split(e.uri, '#')[1] AS eq, e.formula AS formula,
       [x IN collect(DISTINCT s.uri) | split(x, '#')[1]] AS requires,
       head(collect(DISTINCT src.label)) AS source
ORDER BY eq
