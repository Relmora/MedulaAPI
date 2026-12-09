"""Conservative English grounding checks, not a general entailment model."""

import re


def contains_name(text: str, name: str) -> bool:
    normalized = " ".join(text.casefold().split())
    name = " ".join(name.casefold().split())
    return bool(
        name and re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", normalized)
    )


def supports_relation(source: str, predicate: str, target: str, evidence: str) -> bool:
    if not contains_name(evidence, source) or not contains_name(evidence, target):
        return False
    if predicate not in {"LEADS", "OWNS"}:
        return True
    # Require an explicit positive direct object. A project mentioned only in
    # 'security review for Orion' must not become the object of 'leads'.
    subject = re.escape(" ".join(source.casefold().split()))
    obj = re.escape(" ".join(target.casefold().split()))
    verb = (
        r"(?:leads?|led|manages?|managed)"
        if predicate == "LEADS"
        else r"(?:owns?|owned)"
    )
    passive = r"(?:led|managed)" if predicate == "LEADS" else "owned"
    end = r"(?=\s*(?:[.,;:!?]|$|(?:for|of|in|at|and)\b))"
    direct = (
        rf"(?<!\w){subject}\s+{verb}\s+(?:the\s+)?{obj}(?:\s+(?:project|feature))?{end}"
    )
    reverse = rf"(?<!\w){obj}(?:\s+(?:project|feature))?\s+(?:(?:is|was)\s+(?:(?:a|the)\s+)?(?:separate\s+)?(?:project\s+)?)?{passive}\s+by\s+{subject}{end}"
    for sentence in re.split(r"[.!?;\n]", evidence):
        normalized = " ".join(sentence.casefold().split())
        if re.search(direct, normalized) or re.search(reverse, normalized):
            return True
    return False
