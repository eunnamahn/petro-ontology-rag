// Q1. Input variables of an equation with canonical units and validity ranges.
// $eq: equation local name, e.g. "EQ_PI_RADIAL_SS"
MATCH (e:Equation)-[:hasInputVariable]->(v:Variable)
WHERE e.uri ENDS WITH '#' + $eq
RETURN v.symbol AS symbol, v.canonicalUnitPint AS unit, v.minValue AS lo, v.maxValue AS hi
ORDER BY symbol
