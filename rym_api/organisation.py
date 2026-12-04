"""Cheap, deterministic routing for workplace roles. Unknown requests retain user casting."""
import re

ROUTES = (
    (r'\b(salary|pay rise|pay raise|compensation|annual leave|vacation|days? off|four.day week|work four days|resign|promotion|pay increase|marire salariala|concediu)\b', ('status-requester','offline-taker','department-head','town-clerk'), ('hr-partner','senior-on-notice','legal-colleague')),
    (r'\b(admin(?:istrative|istrator)? access|privileged access|permissions|security|mcp|architecture|automati\w*|ai agents?)\b', ('ownership-assigner','escalator','ai-visionary','department-head'), ('senior-on-notice','compliance-officer','contractor')),
    (r'\b(customer|client|outage|incident|production server|backup failed|service down)\b', ('escalator','volunteerer','ownership-assigner','department-head'), ('senior-on-notice','contractor','stockroom-veteran')),
    (r'\b(project|deadline|sprint|stand.up|roadmap|backlog)\b', ('meeting-multiplier','product-owner','scrum-master','volunteerer'), ('senior-on-notice','big-four-consultant')),
)

def route(question):
    for pattern, leads, advisors in ROUTES:
        if re.search(pattern, question or '', re.I):
            return leads, advisors
    return (), ()
