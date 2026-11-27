"""Generates the fictional Halvard Systems handbook and its question set from one table of facts.

Everything comes from the same facts, so every question has a known answer and a known sentence
in a known document that contains it. The settings live in config/corpus.toml.
"""

import json
import random
from dataclasses import dataclass
from pathlib import Path

from settings import load


@dataclass(frozen=True)
class FactTemplate:
    """How one kind of fact is written in a document and asked about in a question.

    The sentence must name its subject, for example "The Lisbon office opened in 2011.",
    so that it still makes sense when a chunk is read on its own.
    """

    sentence: str
    literal: str
    paraphrase: str


OFFICE_FACTS = {
    "manager": FactTemplate(
        "The {office} office is managed by {v}.",
        "Who is the office manager in {office}?",
        "Who runs day-to-day operations at the {office} site?",
    ),
    "opened": FactTemplate(
        "The {office} office opened in {v}.",
        "In what year did the {office} office open?",
        "Since what year has Halvard had a workplace in {office}?",
    ),
    "headcount": FactTemplate(
        "The {office} office has {v} employees.",
        "How many employees work at the {office} office?",
        "How many people are on staff at the {office} location?",
    ),
    "remote_days": FactTemplate(
        "Employees at the {office} office may work remotely up to {v} days per week.",
        "How many remote work days per week are allowed at the {office} office?",
        "If I'm based in {office}, how often can I work from home each week?",
    ),
    "parental_leave_weeks": FactTemplate(
        "Employees based in {office} are entitled to {v} weeks of paid parental leave.",
        "How many weeks of paid parental leave do employees in {office} get?",
        "How long can a new mother or father in {office} stay home after a birth?",
    ),
    "vacation_days": FactTemplate(
        "Employees based in {office} receive {v} vacation days per year.",
        "How many vacation days per year do employees in {office} receive?",
        "How much paid time off per year comes with a job in {office}?",
    ),
}

TEAM_FACTS = {
    "lead": FactTemplate(
        "The {team} team is led by {v}.",
        "Who leads the {team} team?",
        "Who is the boss of the people working on {team}?",
    ),
    "office": FactTemplate(
        "The {team} team is based in the {v} office.",
        "In which office is the {team} team based?",
        "In which city does the {team} group sit?",
    ),
    "size": FactTemplate(
        "The {team} team has {v} members.",
        "How many members does the {team} team have?",
        "How many people work in the {team} group?",
    ),
    "rotation_days": FactTemplate(
        "The {team} on-call rotation changes every {v} days.",
        "How many days does one {team} on-call shift last?",
        "How long is one person on pager duty for {team} before handing over?",
    ),
    "channel": FactTemplate(
        "On-call escalations for the {team} team go to the {v} channel.",
        "Which channel receives on-call escalations for the {team} team?",
        "Where should I ping if {team} systems break in the middle of the night?",
    ),
}

# Services are only ever asked about by their identifier, so they have no paraphrases.
SERVICE_FACTS = {
    "team": FactTemplate("{service} is owned by the {v} team.", "Which team owns {service}?", ""),
    "language": FactTemplate("{service} is written in {v}.", "What language is {service} written in?", ""),
    "tier": FactTemplate("{service} is a tier {v} service.", "What tier is {service}?", ""),
    "slo": FactTemplate(
        "The availability target for {service} is {v} percent.",
        "What is the availability target for {service}?",
        "",
    ),
    "escalation_minutes": FactTemplate(
        "If a page for {service} is not acknowledged within {v} minutes, it escalates to the team lead.",
        "After how many minutes does an unacknowledged page for {service} escalate?",
        "",
    ),
}

PRODUCT_FACTS = {
    "price_eur": FactTemplate(
        "{product} ({sku}) costs {v} EUR per seat per month.",
        "How much does {product} cost per seat per month, in EUR?",
        "What would one user of {product} cost us each month?",
    ),
    "launched": FactTemplate(
        "{product} ({sku}) launched in {v}.",
        "In what year did {product} launch?",
        "Since what year has {product} been on sale?",
    ),
    "manager": FactTemplate(
        "The product manager for {product} ({sku}) is {v}.",
        "Who is the product manager for {product}?",
        "Who decides what goes into the next {product} release?",
    ),
    "max_seats": FactTemplate(
        "A single {product} ({sku}) workspace supports up to {v} seats.",
        "How many seats does a single {product} workspace support?",
        "How many users can share one {product} workspace at most?",
    ),
}


@dataclass(frozen=True)
class PolicyFact:
    key: str
    choices: tuple
    template: FactTemplate


@dataclass(frozen=True)
class Policy:
    code: str
    title: str
    department: str
    facts: tuple[PolicyFact, ...]
    # A policy with a second version changes every fact. The updated questions ask about these.
    has_update: bool = False


def load_policies(policies: dict) -> tuple[Policy, ...]:
    """Builds the policies from the contents of config/policies.toml."""
    return tuple(
        Policy(
            code=policy["code"],
            title=policy["title"],
            department=policy["department"],
            facts=tuple(
                PolicyFact(
                    fact["key"],
                    tuple(fact["choices"]),
                    FactTemplate(fact["sentence"], fact["literal"], fact["paraphrase"]),
                )
                for fact in policy["facts"]
            ),
            has_update=policy["has_update"],
        )
        for policy in policies["policies"]
    )


def policy_templates(policies: tuple[Policy, ...]) -> dict[str, FactTemplate]:
    """Maps every policy fact key, such as "hotel_limit_eur", to its sentence and questions."""
    return {fact.key: fact.template for policy in policies for fact in policy.facts}


# Generic handbook text with no facts in it. It pads documents to a realistic length, the way real
# handbooks are mostly boilerplate around a few rules.
FILLER = [
    "This page is maintained by the owning department and reviewed at least once a year.",
    "If anything here is unclear, ask in the relevant help channel before acting on it.",
    "Managers are expected to make sure their teams know where to find this information.",
    "Exceptions are possible, but they must be agreed in writing before the fact and not afterwards.",
    "We try to keep rules simple, so that most situations can be handled without asking anyone.",
    "Local law always takes precedence where it is more generous than the rules described here.",
    "Please read the whole page once, even if you only came here for a single answer.",
    "Feedback on this page is welcome and helps us keep it accurate and easy to follow.",
    "The goal of this guidance is to treat everyone fairly and consistently across the company.",
    "Decisions under this guidance should be documented in the ticket or email thread where they were made.",
    "New joiners receive a short introduction to these topics during their first week.",
    "Where a rule seems to conflict with common sense, raise it with your manager instead of ignoring it.",
    "Historical versions of this page are kept by the owning department for reference.",
    "Some teams publish additional notes, but those never override the rules on this page.",
    "Requests are handled in the order they arrive, unless there is an urgent business reason.",
    "Approval flows are set up in the internal portal and usually take only a few clicks.",
    "Keep receipts, confirmations and similar records until the request has been fully processed.",
    "Contractors follow their own agreements, which may differ from what is described here.",
    "Repeated misuse of these rules may lead to a conversation with your manager.",
    "The people team publishes a short summary of changes whenever this page is updated.",
    "When in doubt, choose the option that you would be comfortable explaining to a colleague.",
    "These rules apply to all permanent employees unless a section says otherwise.",
    "Questions from customers about this topic should be forwarded to the support team.",
    "The tools mentioned on this page may change, but the underlying principles stay the same.",
    "Team leads can help with interpreting this guidance for a specific situation.",
    "This guidance is part of the employee handbook and is referenced in employment contracts.",
    "A short training module about this topic is available in the learning portal.",
    "Shared calendars should reflect absences and travel so that colleagues can plan around them.",
    "Please do not copy this page into other tools, because copies quickly become outdated.",
    "Each office may add practical details, such as which door to use or where to find supplies.",
    "Incidents, mistakes and near misses are treated as chances to learn and not as reasons to blame.",
    "Good documentation saves time for everyone, so please keep runbooks and wiki pages current.",
    "Our customers trust us with their data, and that trust guides many of the rules described here.",
    "Monitoring dashboards are linked from the internal portal and are visible to every engineer.",
    "Every change to production goes through code review and the standard deployment pipeline.",
    "Handover notes should be short, specific and written so that someone new can follow them.",
    "The engineering wiki describes the deployment pipeline and the review process in more detail.",
    "Team rituals such as planning and retrospectives are organised by each team in its own way.",
]


def make_people(rng: random.Random, vocabulary: dict, count: int) -> list[str]:
    names = [f"{first} {last}" for first in vocabulary["first_names"] for last in vocabulary["last_names"]]
    return rng.sample(names, count)


def make_facts(rng: random.Random, vocabulary: dict, policies: tuple[Policy, ...]) -> dict:
    """Builds the whole fictional company as one dictionary of facts."""
    people = iter(make_people(rng, vocabulary, 40))

    offices = []
    for name in vocabulary["offices"]:
        offices.append(
            {
                "name": name,
                "address": f"{rng.randint(2, 180)} {rng.choice(vocabulary['streets'])}, {name}",
                "manager": next(people),
                "opened": rng.randint(1998, 2021),
                "headcount": rng.randint(40, 400),
                "remote_days": rng.randint(1, 4),
                "parental_leave_weeks": rng.randint(12, 26),
                "vacation_days": rng.randint(22, 30),
            }
        )

    service_words = rng.sample(vocabulary["service_words"], len(vocabulary["service_words"]))
    teams, services = [], []
    for index, name in enumerate(vocabulary["teams"]):
        team_services = []
        for word in service_words[index * 3 : index * 3 + 3]:
            service = {
                "id": f"svc-{word}-{rng.randint(1, 9):02d}",
                "team": name,
                "language": rng.choice(vocabulary["languages"]),
                "tier": rng.randint(1, 3),
                "slo": rng.choice(["99.5", "99.9", "99.95"]),
                "escalation_minutes": rng.choice([5, 10, 15, 30]),
            }
            services.append(service)
            team_services.append(service["id"])
        teams.append(
            {
                "name": name,
                "lead": next(people),
                "office": rng.choice(vocabulary["offices"]),
                "size": rng.randint(5, 14),
                "rotation_days": rng.choice([7, 14]),
                "channel": f"#oncall-{name.lower().replace(' ', '-')}",
                "services": team_services,
            }
        )

    products = []
    for name in vocabulary["products"]:
        products.append(
            {
                "name": f"Halvard {name}",
                "sku": f"SKU-{rng.randint(1000, 9999)}-{rng.choice('ABCDEFGH')}",
                "price_eur": rng.randint(8, 60),
                "launched": rng.randint(2012, 2025),
                "manager": next(people),
                "max_seats": rng.choice([50, 100, 250, 500, 1000]),
            }
        )

    policy_rows = []
    for policy in policies:
        first = {fact.key: rng.choice(fact.choices) for fact in policy.facts}
        versions = [{"version": 1, "effective_date": f"2024-{rng.randint(1, 12):02d}-01", "facts": first}]
        if policy.has_update:
            # The new version raises every numeric fact, so the old and new answers never coincide.
            second = {
                key: value + rng.choice([1, 2]) * (50 if value >= 100 else 1 if value < 10 else 5)
                for key, value in first.items()
            }
            versions.append(
                {"version": 2, "effective_date": f"2026-{rng.randint(1, 9):02d}-01", "facts": second}
            )
        policy_rows.append(
            {
                "code": policy.code,
                "title": policy.title,
                "department": policy.department,
                "versions": versions,
            }
        )

    return {
        "offices": offices,
        "teams": teams,
        "services": services,
        "products": products,
        "policies": policy_rows,
    }


def pad_with_filler(rng: random.Random, fact_sentences: list[str], words: int) -> list[str]:
    """Mixes the fact sentences into paragraphs of filler until the text has about `words` words."""
    sentences = list(fact_sentences)
    pool = []
    while sum(len(s.split()) for s in sentences) < words:
        # The pool is reshuffled only when it runs out, so filler doesn't repeat back to back.
        pool = pool or rng.sample(FILLER, len(FILLER))
        sentences.insert(rng.randint(0, len(sentences)), pool.pop())
    paragraphs, current = [], []
    for sentence in sentences:
        current.append(sentence)
        if len(current) >= rng.randint(3, 6):
            paragraphs.append(" ".join(current))
            current = []
    if current:
        paragraphs.append(" ".join(current))
    return paragraphs


def make_document(
    rng,
    words,
    *,
    document_id,
    title,
    kind,
    department,
    facts,
    entity=None,
    code=None,
    version=1,
    effective_date=None,
):
    """Builds one document. The entity is the name other documents use for this one's subject.

    For example, the Billing team handbook has the entity "Billing team", and a runbook that says
    "owned by the Billing team" therefore links to it.
    """
    body = [f"# {title}"] + pad_with_filler(rng, facts, words)
    return {
        "id": document_id,
        "entity": entity,
        "code": code,
        "title": title,
        "kind": kind,
        "department": department,
        "version": version,
        "effective_date": effective_date,
        "body": "\n\n".join(body),
    }


def make_documents(
    rng: random.Random, facts: dict, words: int, policies: tuple[Policy, ...]
) -> tuple[list[dict], dict]:
    """Writes the documents and returns them with an index from (document id, fact key) to its sentence."""
    documents, sentences = [], {}

    def add(document_id: str, key: str, sentence: str) -> str:
        sentences[(document_id, key)] = sentence
        return sentence

    for office in facts["offices"]:
        doc_id = f"office-{office['name'].lower().replace(' ', '-')}"
        lines = [f"The {office['name']} office is located at {office['address']}."]
        lines += [
            add(doc_id, key, t.sentence.format(office=office["name"], v=office[key]))
            for key, t in OFFICE_FACTS.items()
        ]
        documents.append(
            make_document(
                rng,
                words,
                document_id=doc_id,
                title=f"{office['name']} Office Guide",
                entity=f"{office['name']} office",
                kind="office",
                department="Workplace",
                facts=lines,
            )
        )

    for team in facts["teams"]:
        doc_id = f"team-{team['name'].lower().replace(' ', '-')}"
        lines = [
            add(doc_id, key, t.sentence.format(team=team["name"], v=team[key]))
            for key, t in TEAM_FACTS.items()
        ]
        lines.append(
            f"The {team['name']} team owns {', '.join(team['services'][:-1])} and {team['services'][-1]}."
        )
        documents.append(
            make_document(
                rng,
                words,
                document_id=doc_id,
                title=f"{team['name']} Team Handbook",
                entity=f"{team['name']} team",
                kind="team",
                department="Engineering",
                facts=lines,
            )
        )

    for service in facts["services"]:
        doc_id = f"runbook-{service['id']}"
        lines = [
            add(doc_id, key, t.sentence.format(service=service["id"], v=service[key]))
            for key, t in SERVICE_FACTS.items()
        ]
        documents.append(
            make_document(
                rng,
                words,
                document_id=doc_id,
                title=f"Runbook for {service['id']}",
                entity=service["id"],
                kind="runbook",
                department="Engineering",
                facts=lines,
            )
        )

    for product in facts["products"]:
        doc_id = f"product-{product['sku'].lower()}"
        lines = [
            add(doc_id, key, t.sentence.format(product=product["name"], sku=product["sku"], v=product[key]))
            for key, t in PRODUCT_FACTS.items()
        ]
        documents.append(
            make_document(
                rng,
                words,
                document_id=doc_id,
                title=f"{product['name']} Product Sheet",
                entity=product["name"],
                kind="product",
                department="Product",
                facts=lines,
            )
        )

    templates = policy_templates(policies)
    for policy in facts["policies"]:
        for version in policy["versions"]:
            doc_id = f"{policy['code']}-v{version['version']}"
            lines = [
                add(doc_id, key, templates[key].sentence.format(v=value))
                for key, value in version["facts"].items()
            ]
            if version["version"] > 1:
                lines.insert(
                    0,
                    f"This version takes effect on {version['effective_date']} and replaces "
                    f"version {version['version'] - 1} of {policy['code']}.",
                )
            documents.append(
                make_document(
                    rng,
                    words,
                    document_id=doc_id,
                    code=policy["code"],
                    entity=policy["code"],
                    kind="policy",
                    department=policy["department"],
                    title=f"{policy['code']} {policy['title']} (version {version['version']})",
                    facts=lines,
                    version=version["version"],
                    effective_date=version["effective_date"],
                )
            )

    documents += make_meeting_notes(rng, facts, words)
    return documents, sentences


def make_meeting_notes(rng: random.Random, facts: dict, words: int) -> list[dict]:
    """Writes meeting notes that mention proposed values that were never adopted.

    They are distractors. They use the same words as the real policies, so retrieval finds them,
    and the model has to notice that a proposal is not a rule.
    """
    expenses = next(p for p in facts["policies"] if p["code"] == "FIN-301")["versions"][-1]["facts"]
    office = rng.choice(facts["offices"])
    team = rng.choice(facts["teams"])
    # Every proposed value differs from the real one, so a model that repeats a proposal is wrong.
    hotel, meal = expenses["hotel_limit_eur"] + 40, expenses["meal_allowance_eur"] + 15
    remote, vacation = office["remote_days"] + 1, office["vacation_days"] + 3
    rotation = team["rotation_days"] + 7
    notes = [
        [
            f"Finance presented a proposal to raise the hotel limit to {hotel} EUR per night, "
            "but no decision was made.",
            f"Someone suggested a daily meal allowance of {meal} EUR, "
            "which will be discussed again next quarter.",
        ],
        [
            f"Several people in {office['name']} asked for {remote} remote days per week, "
            "and the request is still under review.",
            f"A pilot with {vacation} vacation days per year was proposed but not approved.",
        ],
        [
            f"The {team['name']} team discussed moving to a {rotation} day on-call rotation, "
            "and agreed to keep the current schedule for now.",
            "The group agreed to revisit the on-call schedule after the next incident review.",
        ],
        [
            "The leadership team discussed opening a new office in Asia, but no location has been chosen.",
            "Product leadership reviewed pricing for all products and decided to keep current prices.",
        ],
    ]
    return [
        make_document(
            rng,
            words,
            document_id=f"notes-{number}",
            kind="note",
            department="Leadership",
            title=f"All-Hands Meeting Notes {number}",
            facts=lines,
            effective_date=f"2026-{rng.randint(1, 10):02d}-15",
        )
        for number, lines in enumerate(notes, start=1)
    ]


def question(kind, text, answer, evidence, outdated_answer=None) -> dict:
    return {
        "type": kind,
        "question": text,
        "answer": None if answer is None else str(answer),
        "outdated_answer": None if outdated_answer is None else str(outdated_answer),
        "evidence": [{"document_id": doc, "sentence": sentence} for doc, sentence in evidence],
    }


def make_questions(
    facts: dict, sentences: dict, vocabulary: dict, policies: tuple[Policy, ...]
) -> dict[str, list[dict]]:
    """Returns every candidate question, grouped by type."""
    candidates = {
        kind: []
        for kind in ["single_fact", "paraphrased", "identifier", "multi_hop", "unanswerable", "updated"]
    }
    teams = {team["name"]: team for team in facts["teams"]}
    offices = {office["name"]: office for office in facts["offices"]}

    def evidence(doc_id, key):
        return [(doc_id, sentences[(doc_id, key)])]

    for office in facts["offices"]:
        doc_id = f"office-{office['name'].lower().replace(' ', '-')}"
        for key, t in OFFICE_FACTS.items():
            candidates["single_fact"].append(
                question(
                    "single_fact", t.literal.format(office=office["name"]), office[key], evidence(doc_id, key)
                )
            )
            candidates["paraphrased"].append(
                question(
                    "paraphrased",
                    t.paraphrase.format(office=office["name"]),
                    office[key],
                    evidence(doc_id, key),
                )
            )

    for team in facts["teams"]:
        doc_id = f"team-{team['name'].lower().replace(' ', '-')}"
        for key, t in TEAM_FACTS.items():
            candidates["single_fact"].append(
                question("single_fact", t.literal.format(team=team["name"]), team[key], evidence(doc_id, key))
            )
            candidates["paraphrased"].append(
                question(
                    "paraphrased", t.paraphrase.format(team=team["name"]), team[key], evidence(doc_id, key)
                )
            )

    for service in facts["services"]:
        doc_id = f"runbook-{service['id']}"
        for key, t in SERVICE_FACTS.items():
            candidates["identifier"].append(
                question(
                    "identifier", t.literal.format(service=service["id"]), service[key], evidence(doc_id, key)
                )
            )
        team = teams[service["team"]]
        team_doc = f"team-{team['name'].lower().replace(' ', '-')}"
        owner = evidence(doc_id, "team")
        candidates["multi_hop"] += [
            question(
                "multi_hop",
                f"Who leads the team that owns {service['id']}?",
                team["lead"],
                owner + evidence(team_doc, "lead"),
            ),
            question(
                "multi_hop",
                f"In which office is the team that owns {service['id']} based?",
                team["office"],
                owner + evidence(team_doc, "office"),
            ),
            question(
                "multi_hop",
                f"Which channel receives on-call escalations for the team that owns {service['id']}?",
                team["channel"],
                owner + evidence(team_doc, "channel"),
            ),
        ]

    for team in facts["teams"]:
        office = offices[team["office"]]
        candidates["multi_hop"].append(
            question(
                "multi_hop",
                f"Who manages the office where the {team['name']} team is based?",
                office["manager"],
                evidence(f"team-{team['name'].lower().replace(' ', '-')}", "office")
                + evidence(f"office-{office['name'].lower().replace(' ', '-')}", "manager"),
            )
        )

    for product in facts["products"]:
        doc_id = f"product-{product['sku'].lower()}"
        for key, t in PRODUCT_FACTS.items():
            candidates["single_fact"].append(
                question(
                    "single_fact",
                    t.literal.format(product=product["name"]),
                    product[key],
                    evidence(doc_id, key),
                )
            )
            candidates["paraphrased"].append(
                question(
                    "paraphrased",
                    t.paraphrase.format(product=product["name"]),
                    product[key],
                    evidence(doc_id, key),
                )
            )
            # The identifier questions name the product only by its SKU code.
            candidates["identifier"].append(
                question(
                    "identifier",
                    t.literal.format(product=product["sku"]),
                    product[key],
                    evidence(doc_id, key),
                )
            )

    templates = policy_templates(policies)
    for policy in facts["policies"]:
        latest = policy["versions"][-1]
        doc_id = f"{policy['code']}-v{latest['version']}"
        for key, value in latest["facts"].items():
            t = templates[key]
            if len(policy["versions"]) > 1:
                old = policy["versions"][0]["facts"][key]
                for text in [t.literal, t.paraphrase]:
                    candidates["updated"].append(question("updated", text, value, evidence(doc_id, key), old))
                continue
            candidates["single_fact"].append(question("single_fact", t.literal, value, evidence(doc_id, key)))
            candidates["paraphrased"].append(
                question("paraphrased", t.paraphrase, value, evidence(doc_id, key))
            )
            code_question = f"According to policy {policy['code']}, {t.literal[0].lower()}{t.literal[1:]}"
            candidates["identifier"].append(
                question("identifier", code_question, value, evidence(doc_id, key))
            )

    candidates["unanswerable"] = [
        question("unanswerable", text, None, []) for text in unanswerable_questions(facts, vocabulary)
    ]
    return candidates


def unanswerable_questions(facts: dict, vocabulary: dict) -> list[str]:
    """Asks about things that don't exist, and about details the handbook never mentions."""
    texts = []
    for office in vocabulary["missing_offices"]:
        texts += [t.literal.format(office=office) for t in OFFICE_FACTS.values()]
    for word in vocabulary["missing_service_words"]:
        texts += [f"Which team owns svc-{word}-04?", f"What is the availability target for svc-{word}-07?"]
    texts += [
        "What is the monthly price per seat of SKU-4410-Q?",
        "Who is the product manager for SKU-9001-Z?",
        "According to policy FIN-377, what is the parking allowance?",
        "According to policy HR-188, how many days of bereavement leave are granted?",
        "Who founded Halvard Systems?",
        "What was Halvard Systems' revenue last year?",
    ]
    for office in facts["offices"]:
        texts += [
            f"What is the monthly parking fee at the {office['name']} office?",
            f"How many meeting rooms does the {office['name']} office have?",
        ]
    for team in facts["teams"][:5]:
        texts.append(f"What is the yearly budget of the {team['name']} team?")
    return texts


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as file:
        for row in rows:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")


def main() -> None:
    corpus, paths = load("corpus"), load("paths")
    policies = load_policies(load("policies"))
    rng = random.Random(corpus["seed"])

    facts = make_facts(rng, corpus["vocabulary"], policies)
    documents, sentences = make_documents(rng, facts, corpus["words_per_document"], policies)
    candidates = make_questions(facts, sentences, corpus["vocabulary"], policies)

    questions = []
    for kind, count in corpus["question_counts"].items():
        questions += rng.sample(candidates[kind], min(count, len(candidates[kind])))
    for number, row in enumerate(questions, start=1):
        row["id"] = f"q{number:03d}"

    Path(paths["facts_file"]).write_text(json.dumps(facts, indent=2, ensure_ascii=False) + "\n")
    write_jsonl(Path(paths["documents_file"]), documents)
    write_jsonl(Path(paths["questions_file"]), questions)

    words = sum(len(d["body"].split()) for d in documents)
    print(f"Wrote {len(documents)} documents ({words:,} words) to {paths['documents_file']}")
    print(f"Wrote {len(questions)} questions to {paths['questions_file']}")
    for kind in corpus["question_counts"]:
        print(f"  {kind:14}{sum(q['type'] == kind for q in questions):>4}")


if __name__ == "__main__":
    main()
