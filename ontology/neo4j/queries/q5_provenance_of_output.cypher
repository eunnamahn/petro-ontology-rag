// Q5. Provenance path: output variable <- equation -> source, for traceable answers.
// $symbol: output variable symbol, e.g. "J"
MATCH (v:Variable {symbol: $symbol})<-[:hasOutputVariable]-(e:Equation)-[:wasDerivedFrom]->(src)
RETURN split(e.uri, '#')[1] AS eq, src.label AS source
ORDER BY eq
