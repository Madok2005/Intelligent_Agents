"""Lab 4: NetLink Ghana complaint workflow (LangGraph).

Graph (see Part A):
    START -> classify  ┐
    START -> sentiment ┴-> join -> route -> billing|network|account|other
                                         -> draft -> check -PASS-> END
                                                      |FAIL (revisions < 1)
                                                      -> revise -> check

Patterns:  parallelisation = classify + sentiment
           routing         = the four team nodes
           chaining        = draft -> check
           evaluator-opt.  = check <-> revise (capped)

Run:  python workflow.py "My internet has been down for two days"
      python workflow.py  # use the first complaint in tests/complaints.md
"""
import os
import sys
import random
import re
from datetime import datetime
from pathlib import Path
from typing import TypedDict

from dotenv import load_dotenv
from litellm import completion
from langgraph.graph import StateGraph, START, END

load_dotenv()
MODEL = os.getenv("LLM_MODEL")

# ---- Config ---------------------------------------------------------------
USE_SKILL = os.getenv("USE_SKILL", "1") == "1"   # switch off for the baseline run
MAX_REVISIONS = 1                                # cap the evaluator-optimizer loop
SKILL_DIR = Path(__file__).parent / "skills" / "complaint-reply"
CATEGORIES = ["billing", "network", "account", "other"]
SENTIMENTS = ["positive", "neutral", "negative", "angry"]


# ---- Step 1: state and helpers -------------------------------------------
class State(TypedDict, total=False):
    complaint: str
    category: str
    sentiment: str
    team: str
    next_steps: str
    reply: str
    verdict: str
    revisions: int


class Complaints:
    """Load sample complaint cases from the lab's Markdown test file."""

    @staticmethod
    def load_cases(path: str | Path | None = None) -> list[dict[str, str]]:
        complaints_file = (
            Path(path) if path is not None
            else Path(__file__).parent / "tests" / "complaints.md"
        )
        text = complaints_file.read_text(encoding="utf-8")
        parts = re.split(r"^## ", text, flags=re.M)[1:]
        cases = []
        for part in parts:
            heading, _, complaint = part.partition("\n")
            cases.append({"case": heading.strip(), "complaint": complaint.strip()})
        return cases


def llm(system: str, user: str) -> str:
    r = completion(model=MODEL, temperature=0, messages=[
        {"role": "system", "content": system}, {"role": "user", "content": user}])
    return r.choices[0].message.content.strip()


def _pick(text: str, allowed: list[str], default: str) -> str:
    """Return the first allowed label found in the model output (models add noise)."""
    t = text.lower()
    for label in allowed:
        if label in t:
            return label
    return default


def classify(state: State) -> dict:
    # TODO (Step 1): improve the prompt after you see which complaints it gets wrong.
    system = (
        "Classify a customer complaint for an internet service provider. "
        "Answer with exactly one word from: billing, network, account, other.\n"
        "- billing: charges, refunds, payments, invoices, data bundle costs\n"
        "- network: slow or no internet, outages, router or signal problems\n"
        "- account: login, password, plan changes, personal details, cancellation\n"
        "- other: praise, general questions, anything that fits none of the above"
    )
    return {"category": _pick(llm(system, state["complaint"]), CATEGORIES, "other")}


def sentiment(state: State) -> dict:
    # TODO (Step 1): add a one-line description of each label if results look off.
    system = ("Rate the customer's sentiment. Answer with exactly one word from: "
              "positive, neutral, negative, angry.")
    # check 'angry' before 'negative' ordering matters little here, but keep list order explicit
    return {"sentiment": _pick(llm(system, state["complaint"]), SENTIMENTS, "neutral")}


# ---- Step 2: one small node per team -------------------------------------
# TODO (Step 2): adjust the team names and next steps to match your policy.md.
def billing(state: State) -> dict:
    return {"team": "Billing Team",
            "next_steps": "Review the charge against the customer's statement and respond within 2 working days."}


def network(state: State) -> dict:
    return {"team": "Network Operations",
            "next_steps": "Run a line check and dispatch a technician if needed within 24 hours."}


def account(state: State) -> dict:
    return {"team": "Account Services",
            "next_steps": "Verify the customer's identity and fix the account issue within 1 working day."}


def other(state: State) -> dict:
    return {"team": "Customer Care",
            "next_steps": "A customer care agent will review and respond within 2 working days."}


def route(state: State) -> str:
    return state.get("category", "other") if state.get("category") in CATEGORIES else "other"


# ---- Step 4: load the skill (used by draft) ------------------------------
def load_skill_text() -> str:
    """SKILL.md + policy file, for the system message. Empty string = baseline."""
    if not USE_SKILL:
        return ""
    skill_file = SKILL_DIR / "SKILL.md"
    if not skill_file.exists():
        raise FileNotFoundError(
            f"USE_SKILL is on but {skill_file} is missing. Create it (Step 4) "
            "or run with USE_SKILL=0 for the baseline.")
    parts = [skill_file.read_text(encoding="utf-8")]
    policy = SKILL_DIR / "references" / "policy.md"
    if policy.exists():
        parts.append("# POLICY (reference)\n" + policy.read_text(encoding="utf-8"))
    return "\n\n".join(parts)


def make_ticket() -> str:
    """Ticket in the format NL-YYYY-NNNN (the skill requires it)."""
    return f"NL-{datetime.now().year}-{random.randint(1, 9999):04d}"


# ---- Step 3: chaining and evaluator-optimizer ----------------------------
def draft(state: State) -> dict:
    # TODO (Step 3): write the reply. Use load_skill_text() as (part of) the system message.
    # Give the model: complaint, category, sentiment, team, next_steps, ticket number.
    # Tip for the Step 3 checkpoint: temporarily weaken this prompt so `check` fails once.
    skill = load_skill_text()
    system = (skill or "You write short, polite replies to customer complaints for NetLink Ghana.")
    user = (f"Complaint: {state['complaint']}\nCategory: {state['category']}\n"
            f"Sentiment: {state['sentiment']}\nTeam: {state['team']}\n"
            f"Next steps: {state['next_steps']}\nTicket: {make_ticket()}\n\nWrite the reply.")
    return {"reply": llm(system, user), "revisions": 0}


def check(state: State) -> dict:
    # TODO (Step 3): answer ONLY "PASS" or "FAIL: <reason>".
    # Criteria: apology, ticket number (NL-YYYY-NNNN), a next step. Add skill rules in Step 4.
    system = ("You are a strict reviewer. Reply with PASS or FAIL: <reason>. "
              "PASS only if the reply (1) apologises, (2) contains a ticket number like NL-2026-0001, "
              "and (3) states a next step.")
    return {"verdict": llm(system, state["reply"])}


def revise(state: State) -> dict:
    # TODO (Step 3): fix the reply using the verdict's reason.
    system = "Rewrite the reply so it fixes the problems listed. Keep the same ticket number. Output only the reply."
    user = f"Reply:\n{state['reply']}\n\nProblems:\n{state['verdict']}"
    return {"reply": llm(system, user), "revisions": state.get("revisions", 0) + 1}


def after_check(state: State) -> str:
    failed = state.get("verdict", "").strip().upper().startswith("FAIL")
    return "revise" if failed and state.get("revisions", 0) < MAX_REVISIONS else END


# ---- Build the graph -----------------------------------------------------
def build_app():
    g = StateGraph(State)
    for name, fn in [("classify", classify), ("sentiment", sentiment),
                     ("join", lambda s: {}), ("billing", billing), ("network", network),
                     ("account", account), ("other", other),
                     ("draft", draft), ("check", check), ("revise", revise)]:
        g.add_node(name, fn)

    g.add_edge(START, "classify")
    g.add_edge(START, "sentiment")
    g.add_edge(["classify", "sentiment"], "join")          # wait for both
    g.add_conditional_edges("join", route, {c: c for c in CATEGORIES})

    for team in CATEGORIES:                                # Step 3: every team -> draft
        g.add_edge(team, "draft")
    g.add_edge("draft", "check")
    g.add_conditional_edges("check", after_check, {"revise": "revise", END: END})
    g.add_edge("revise", "check")
    return g.compile()


def run(complaint: str) -> State:
    return build_app().invoke({"complaint": complaint, "revisions": 0})


if __name__ == "__main__":
    app = build_app()
    if "--graph" in sys.argv:                              # Step 2: save the Mermaid graph as evidence
        mermaid = app.get_graph().draw_mermaid()
        Path("evidence").mkdir(exist_ok=True)
        Path("evidence/graph.mmd").write_text(mermaid, encoding="utf-8")
        print(mermaid)
    else:
        text = " ".join(sys.argv[1:])
        if not text:
            cases = Complaints.load_cases()
            if not cases:
                raise ValueError("No sample complaints found in tests/complaints.md.")
            text = cases[0]["complaint"]
        print(f"complaint: {text}")
        out = app.invoke({"complaint": text, "revisions": 0})
        for k in ["category", "sentiment", "team", "verdict", "revisions", "reply"]:
            print(f"{k}: {out.get(k)}")
