"""Support inbox: synthetic incoming customer emails (grievances, refund
requests, policy questions) and AI-assisted, policy-grounded reply drafting.

Deliberately NOT autonomous like the WhatsApp Concierge -- this is "assisted"
AI: it drafts, a human support rep reviews/edits/sends. The point being
demonstrated is a support rep handling many cases who can't be expected to
remember every customer's history, getting a grounded draft + a one-line
customer summary instead of starting from a blank reply.
"""
from __future__ import annotations

import itertools
import time
from dataclasses import dataclass, field

import llm
import nlp
import policies

_counter = itertools.count(1)

# (customer_id, subject, body, case_type) -- a handful of plausible cases per
# demo persona, spanning the case types support teams actually deal with.
CASE_SEEDS = [
    # ── Aanya (bargain hunter, Hindi-speaking, Delhi) ────────────────────
    ("DEMO_AANYA", "Diwali Kurta — size M nahi mila",
     "Namaste, maine Royal Diwali Kurta Set order kiya tha size M mein, lekin L mila. "
     "Diwali se pehle exchange chahiye please, bahut urgent hai!",
     "exchange_request"),
    ("DEMO_AANYA", "Discount code DIWALI10 kaam nahi kar raha",
     "Aapne email mein DIWALI10 code bheja tha, lekin checkout par apply nahi ho raha. "
     "Total Rs.1899 dikha raha hai. Kripya check karein.",
     "policy_question"),
    ("DEMO_AANYA", "Order 9 din baad bhi nahi aaya",
     "Maine 9 din pehle order kiya tha, abhi tak processing show ho raha hai. "
     "Yeh bilkul unacceptable hai — ya toh deliver karo ya refund do!",
     "shipping_question"),

    # ── Kavitha (bargain hunter, Kannada, Bengaluru) ──────────────────────
    ("DEMO_KAVITHA", "Palazzo Set wrong colour delivered",
     "Nanu green color select madidde, aadre red color bandu. Please correct product kali "
     "athava refund kodi. Bengaluru address ide.",
     "complaint"),
    ("DEMO_KAVITHA", "Discount ella order ge siguttada?",
     "Summer sale discount ella products ge apply aguttada? Palazzo Set ge bere offer ideyaa?",
     "policy_question"),

    # ── Rohan (loyalist, English, Mumbai) ────────────────────────────────
    ("DEMO_ROHAN", "Mountain Wool Jacket — torn pocket on arrival",
     "The Mountain Wool Jacket I ordered arrived with a torn pocket lining. "
     "Reporting within 24 hours as required. Please arrange replacement — order EK-8821.",
     "complaint"),
    ("DEMO_ROHAN", "Exchange jacket for size Large",
     "I ordered the Mountain Wool Jacket in Medium but it is a bit snug. "
     "Can I exchange for a Large? It has not been worn.",
     "exchange_request"),
    ("DEMO_ROHAN", "Formal Blazer — pre-order availability",
     "Interested in the Formal Charcoal Blazer for a wedding in 3 weeks. "
     "Is size 40 in stock? Can I get expedited delivery to Mumbai?",
     "policy_question"),

    # ── Arjun (loyalist, Telugu, Hyderabad) ──────────────────────────────
    ("DEMO_ARJUN", "IPL jerseys — pre-match delivery guarantee",
     "IPL final Sunday ki mundu jerseys kavali. Express delivery guaranteed ga untundaa? "
     "Order EK-9102. Hyderabad ki deliver avutundaa?",
     "shipping_question"),
    ("DEMO_ARJUN", "Unisex jersey size wrong — need XL",
     "Cart lo L select chesanu, kani L size takkuva ga undi. XL ki exchange cheyagalara? "
     "Inka ship avvaledu ani tracking lo undi.",
     "exchange_request"),

    # ── Anita (loyalist, English, Bengaluru) ──────────────────────────────
    ("DEMO_ANITA", "Early access to End-of-Season Sale not received",
     "I received an email about early access to the End-of-Season Sale. "
     "Have not received my access code yet. Can you resend it?",
     "policy_question"),
    ("DEMO_ANITA", "Office Co-ord — wrong size shipped",
     "I ordered size M in the Office Formal Co-ord but received size S. "
     "Need this for a Monday presentation. Can you prioritise the exchange?",
     "exchange_request"),

    # ── Priya (high intent, Tamil, Chennai) ──────────────────────────────
    ("DEMO_PRIYA", "Navratri Chaniya Choli — blouse stitching query",
     "Choli fully stitched-a? Blouse measurements enter panna mudiuma checkout-la? "
     "Navratri-ku ready-a irukkanum, please confirm pannunga.",
     "policy_question"),
    ("DEMO_PRIYA", "Cancel Lehenga — want different colour",
     "Blush Pink Lehenga Choli order panniten, aana Red colour vennum. "
     "Innum ship aagala — cancel panni Red order panna mudiyuma?",
     "cancellation"),

    # ── Vikram (high intent, Marathi, Pune) ──────────────────────────────
    ("DEMO_VIKRAM", "Sherwani alteration service — Pune",
     "Wedding Sherwani Ivory milala. Mala alteration karaychi aahe — Pune madhye "
     "tailoring service aahe ka? Lagnacha din 3 aathvadyanvar aahe.",
     "policy_question"),
    ("DEMO_VIKRAM", "Diwali Kurta Set — delivery before Diwali?",
     "Diwali la 4 divas baaki aaheta. Kurta Set order kela — guaranteed delivery hoel ka? "
     "Express option kiti rupaye aadheek?",
     "shipping_question"),

    # ── Farhan (high intent, Hindi, Lucknow) ──────────────────────────────
    ("DEMO_FARHAN", "Eid gift wrap — Friday delivery chahiye",
     "Festive Linen Kurta order kiya hai — Eid gift ke liye gift wrap chahiye. "
     "Friday tak guaranteed delivery milegi kya? Lucknow address hai.",
     "shipping_question"),
    ("DEMO_FARHAN", "COD option nahi dikh raha checkout mein",
     "Cart mein product hai lekin checkout par COD option nahi aa raha. "
     "Sirf UPI dikh raha hai. Kripya help karein.",
     "policy_question"),

    # ── Meera (browser, Bengali, Kolkata) ────────────────────────────────
    ("DEMO_MEERA", "Tant Saree — custom blouse stitching",
     "Durga Puja Tant Saree niyechi. Custom blouse stitching ki option ache? "
     "Measurements ki bhabe debo? Kolkata te deliver hobe na?",
     "policy_question"),
    ("DEMO_MEERA", "Banarasi Silk Saree — authenticity",
     "Banarasi Silk Saree ki satti authentic Banarasi? Kono certificate ba tag ache? "
     "Price ta onek beshi mone hochhe, tai janate chai.",
     "policy_question"),

    # ── Rahul (browser, Gujarati, Ahmedabad) ──────────────────────────────
    ("DEMO_RAHUL", "Summer Clearance discount apply nathi thatu",
     "Email ma 15% off Summer Clearance offer hatu. Checkout par discount apply "
     "nathi thatu. Promo code hoy to apo please.",
     "policy_question"),
    ("DEMO_RAHUL", "Navratri Chaniya Choli gift wrap for wife",
     "Wife mate Navratri gift karvu che. Gift wrapping option aahe? "
     "Garba raat pehla pahonchse guarantee che?",
     "policy_question"),
]


@dataclass
class SupportCase:
    case_id: int
    customer_id: str
    subject: str
    body: str
    case_type: str
    status: str = "open"  # open -> drafted -> resolved
    created_at: float = field(default_factory=time.time)
    sentiment: str = "neutral"
    intent: str = "browsing"
    policy: dict | None = None
    ai_draft: str | None = None
    draft_source: str | None = None
    reply_text: str | None = None
    replied_at: float | None = None


class SupportCaseStore:
    def __init__(self):
        self.cases: dict[int, SupportCase] = {}
        for customer_id, subject, body, case_type in CASE_SEEDS:
            classification = nlp.classify_message(body)
            case = SupportCase(
                case_id=next(_counter), customer_id=customer_id, subject=subject, body=body,
                case_type=case_type, sentiment=classification["sentiment"], intent=classification["intent"],
                policy=policies.match_policy(case_type),
            )
            self.cases[case.case_id] = case

    def list(self, customer_id: str | None = None, status: str | None = None) -> list[SupportCase]:
        out = list(self.cases.values())
        if customer_id:
            out = [c for c in out if c.customer_id == customer_id]
        if status:
            out = [c for c in out if c.status == status]
        out.sort(key=lambda c: c.created_at, reverse=True)
        return out

    def get(self, case_id: int) -> SupportCase:
        return self.cases[case_id]

    def draft(self, case_id: int, first_name: str, segment_label: str, context_summary: str) -> SupportCase:
        case = self.cases[case_id]
        policy_title = case.policy["title"] if case.policy else None
        policy_text = case.policy["text"] if case.policy else None
        text, source = llm.draft_support_reply(
            first_name, segment_label, case.subject, case.body, case.case_type,
            policy_title, policy_text, context_summary,
        )
        case.ai_draft = text
        case.draft_source = source
        if case.status == "open":
            case.status = "drafted"
        return case

    def reply(self, case_id: int, text: str) -> SupportCase:
        case = self.cases[case_id]
        case.reply_text = text
        case.replied_at = time.time()
        case.status = "resolved"
        return case

    def analytics(self) -> dict:
        cases = list(self.cases.values())
        by_status: dict[str, int] = {}
        by_type: dict[str, int] = {}
        by_sentiment: dict[str, int] = {}
        for c in cases:
            by_status[c.status] = by_status.get(c.status, 0) + 1
            by_type[c.case_type] = by_type.get(c.case_type, 0) + 1
            by_sentiment[c.sentiment] = by_sentiment.get(c.sentiment, 0) + 1
        return {
            "total": len(cases), "by_status": by_status, "by_type": by_type, "by_sentiment": by_sentiment,
        }
