"""Typed decisions from a System One model (TypeSafe's Jev), for navigation only.

A decision model returns a probability
over answers the caller wrote, never text, so it can order a list or raise a flag and cannot write a
claim. The house uses it under one rule: it may raise and never lower. It reorders pages to read
and can lift a near-miss CLEAR to REVIEW; it never removes a page from a card, never clears a
flag, and never decides identity, tier or canon.
"""
