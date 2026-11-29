"""Comparison arms B0-B3 for the H1 gate: plain LLM, vector-free RAG, RAG + calculator tool.

None of these arms touches the ontology, the validator or the guarded executor. They exist to
measure how often a general system returns a number where it should refuse (invalid execution).
"""
