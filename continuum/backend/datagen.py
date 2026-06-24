"""Synthetic customer + journey generator with a known ground-truth treatment
effect (so predicted-vs-actual validation is possible), PLUS a chronological
event stream so the data can be replayed live instead of consumed as a static
batch. This is the key structural change from the original Foresight dummy:
the dataset is a *timeline to live through*, not a table to chart.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import config as C
import occasions as O


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-x))


TAU_BASE = {
    "cart_recovery_push": {"bargain_hunter": 0.10, "loyalist": 0.03, "browser": 0.05, "high_intent": 0.14},
    "personalized_email": {"bargain_hunter": 0.05, "loyalist": 0.10, "browser": 0.08, "high_intent": 0.06},
    "sms_discount":       {"bargain_hunter": 0.12, "loyalist": 0.02, "browser": 0.04, "high_intent": 0.08},
    "retargeting_social": {"bargain_hunter": 0.04, "loyalist": 0.04, "browser": 0.11, "high_intent": 0.05},
}


def true_tau(intervention: str, segment: np.ndarray, price_sensitivity: np.ndarray) -> np.ndarray:
    base = np.array([TAU_BASE[intervention][s] for s in segment])
    if intervention == "sms_discount":
        base = base * (0.5 + price_sensitivity)
    elif intervention == "cart_recovery_push":
        base = base * (1.2 - 0.4 * price_sensitivity)
    return base


def generate_customers(n: int = C.N_CUSTOMERS, seed: int = C.SEED) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    seg_keys = C.SEGMENT_KEYS
    seg_probs = np.array([C.SEGMENTS[k]["prop"] for k in seg_keys])
    seg_probs = seg_probs / seg_probs.sum()
    segment = rng.choice(seg_keys, size=n, p=seg_probs)

    engagement = rng.beta(2.0, 2.0, size=n)
    price_sensitivity = rng.beta(2.0, 2.0, size=n)
    first_name = rng.choice(
        ["Aanya", "Rohan", "Mira", "Kabir", "Zoe", "Liam", "Sara", "Devan",
         "Priya", "Omar", "Lena", "Theo", "Nadia", "Ishaan", "Maya", "Eli"], size=n)
    customer_id = np.array([f"C{100000+i}" for i in range(n)])

    seg_intent_offset = {"bargain_hunter": -0.1, "loyalist": 0.3, "browser": -0.4, "high_intent": 0.8}
    intent_off = np.array([seg_intent_offset[s] for s in segment])
    p_consideration = _sigmoid(1.1 + 1.4 * (engagement - 0.5))
    reached_consideration = rng.random(n) < p_consideration
    p_intent = _sigmoid(0.65 + 1.6 * (engagement - 0.5) + intent_off)
    reached_intent = reached_consideration & (rng.random(n) < p_intent)

    seg_purchase_offset = {"bargain_hunter": -0.4, "loyalist": 0.5, "browser": -0.2, "high_intent": 0.8}
    purch_off = np.array([seg_purchase_offset[s] for s in segment])
    logit_p0 = -0.9 + purch_off + 1.2 * (engagement - 0.5) - 0.3 * (price_sensitivity - 0.5)
    p0 = _sigmoid(logit_p0)

    assigned_treatment = rng.choice(["control"] + C.INTERVENTION_KEYS, size=n)
    p1 = {k: np.clip(p0 + true_tau(k, segment, price_sensitivity), 0.0, 0.97) for k in C.INTERVENTION_KEYS}

    converted = np.zeros(n, dtype=bool)
    for i in range(n):
        if not reached_intent[i]:
            continue
        t = assigned_treatment[i]
        p = p0[i] if t == "control" else p1[t][i]
        converted[i] = rng.random() < p
    reached_purchase = reached_intent & converted
    reached_retention = reached_purchase & (rng.random(n) < 0.55)

    preferred_channel = {}  # marketing-channel preference, kept for realism
    channel_pref = {
        "bargain_hunter": [0.15, 0.30, 0.20, 0.35],
        "loyalist":       [0.35, 0.10, 0.35, 0.20],
        "browser":        [0.20, 0.15, 0.15, 0.50],
        "high_intent":    [0.30, 0.25, 0.30, 0.15],
    }
    preferred_channel = np.array([rng.choice(C.NBA_CHANNELS, p=channel_pref[s]) for s in segment])

    # Taste tags (occasion/style tags) -- purely so the trend engine + CRM
    # audience-size estimates have a real population to compute against,
    # independent of whatever the live demo shopper does in the storefront.
    tag_pool = O.ALL_TAGS
    preferred_tags = [
        ",".join(rng.choice(tag_pool, size=rng.integers(2, 5), replace=False))
        for _ in range(n)
    ]

    df = pd.DataFrame({
        "customer_id": customer_id,
        "first_name": first_name,
        "segment": segment,
        "engagement_propensity": engagement,
        "price_sensitivity": price_sensitivity,
        "preferred_channel": preferred_channel,
        "reached_consideration": reached_consideration,
        "reached_intent": reached_intent,
        "reached_purchase": reached_purchase,
        "reached_retention": reached_retention,
        "assigned_treatment": assigned_treatment,
        "converted": converted,
        "p0": p0,
        "preferred_tags": preferred_tags,
    })
    for k in C.INTERVENTION_KEYS:
        df[f"p1_{k}"] = p1[k]
    return df


DEMO_PERSONAS = [
    # ── Segment: bargain_hunter ──────────────────────────────────────────
    {"customer_id": "DEMO_AANYA",   "first_name": "Aanya",   "segment": "bargain_hunter",
     "engagement_propensity": 0.62, "price_sensitivity": 0.78, "preferred_channel": "sms",
     "preferred_language": "hi-IN", "city": "Delhi",
     "preferred_tags": "diwali,ethnic,festive,gifting"},

    {"customer_id": "DEMO_KAVITHA", "first_name": "Kavitha", "segment": "bargain_hunter",
     "engagement_propensity": 0.55, "price_sensitivity": 0.82, "preferred_channel": "sms",
     "preferred_language": "kn-IN", "city": "Bengaluru",
     "preferred_tags": "casual,summer,cotton,ethnic"},

    # ── Segment: loyalist ────────────────────────────────────────────────
    {"customer_id": "DEMO_ROHAN",   "first_name": "Rohan",   "segment": "loyalist",
     "engagement_propensity": 0.71, "price_sensitivity": 0.35, "preferred_channel": "email",
     "preferred_language": "en-IN", "city": "Mumbai",
     "preferred_tags": "wedding,sherwani,ethnic,formal"},

    {"customer_id": "DEMO_ARJUN",   "first_name": "Arjun",   "segment": "loyalist",
     "engagement_propensity": 0.88, "price_sensitivity": 0.25, "preferred_channel": "email",
     "preferred_language": "te-IN", "city": "Hyderabad",
     "preferred_tags": "ipl,cricket,sports,casual"},

    {"customer_id": "DEMO_ANITA",   "first_name": "Anita",   "segment": "loyalist",
     "engagement_propensity": 0.76, "price_sensitivity": 0.30, "preferred_channel": "email",
     "preferred_language": "en-IN", "city": "Bengaluru",
     "preferred_tags": "western,formal,party,office"},

    # ── Segment: high_intent ─────────────────────────────────────────────
    {"customer_id": "DEMO_PRIYA",   "first_name": "Priya",   "segment": "high_intent",
     "engagement_propensity": 0.85, "price_sensitivity": 0.45, "preferred_channel": "app_push",
     "preferred_language": "ta-IN", "city": "Chennai",
     "preferred_tags": "navratri,garba,lehenga,festive"},

    {"customer_id": "DEMO_VIKRAM",  "first_name": "Vikram",  "segment": "high_intent",
     "engagement_propensity": 0.79, "price_sensitivity": 0.40, "preferred_channel": "app_push",
     "preferred_language": "mr-IN", "city": "Pune",
     "preferred_tags": "wedding,ethnic,kurta,diwali"},

    {"customer_id": "DEMO_FARHAN",  "first_name": "Farhan",  "segment": "high_intent",
     "engagement_propensity": 0.82, "price_sensitivity": 0.50, "preferred_channel": "app_push",
     "preferred_language": "hi-IN", "city": "Lucknow",
     "preferred_tags": "ethnic,festive,gifting,wedding"},

    # ── Segment: browser ────────────────────────────────────────────────
    {"customer_id": "DEMO_MEERA",   "first_name": "Meera",   "segment": "browser",
     "engagement_propensity": 0.48, "price_sensitivity": 0.65, "preferred_channel": "social",
     "preferred_language": "bn-IN", "city": "Kolkata",
     "preferred_tags": "saree,ethnic,festive,durga_puja"},

    {"customer_id": "DEMO_RAHUL",   "first_name": "Rahul",   "segment": "browser",
     "engagement_propensity": 0.42, "price_sensitivity": 0.70, "preferred_channel": "social",
     "preferred_language": "gu-IN", "city": "Ahmedabad",
     "preferred_tags": "navratri,garba,casual,summer"},
]

# Pre-seeded cross-channel conversation history for each demo persona.
# Loaded into MemoryStore on startup so demos start mid-conversation.
# Format: list of (channel, role, text) tuples, oldest first.
DEMO_CHAT_SEEDS: dict[str, list[tuple[str, str, str]]] = {
    "DEMO_AANYA": [
        ("shop",     "system",   "Customer added 'Royal Diwali Kurta Set' (₹1,899) to cart"),
        ("whatsapp", "customer", "Kya Diwali kurta available hai size M mein?"),
        ("whatsapp", "agent",    "Haan Aanya ji! Royal Diwali Kurta Set size M mein available hai — ₹1,899 mein. Bahut popular hai is season mein! 🪔"),
        ("whatsapp", "customer", "Okay add kar diya cart mein. Delivery kitne din lagegi?"),
        ("whatsapp", "agent",    "Standard delivery 3-5 business days lagti hai Delhi ke liye. Express delivery bhi available hai ₹99 extra mein — 2-3 din mein milega!"),
        ("email_support", "customer", "Hi, I added the Diwali kurta to my cart but haven't checked out. Is there a discount available?"),
        ("email_support", "agent",    "Hi Aanya! We see you've saved the Royal Diwali Kurta Set — you're just ₹300 away from free shipping. Use code DIWALI10 for 10% off on orders above ₹1,500!"),
    ],
    "DEMO_KAVITHA": [
        ("shop",     "system",   "Customer viewed 'Everyday Cotton Kurti' (popular item)"),
        ("shop",     "system",   "Customer added 'Breezy Palazzo Set' (₹1,199) to cart"),
        ("whatsapp", "customer", "Nanu cotton kurti beku, wash easy agbeku"),
        ("whatsapp", "agent",    "Kavitha avare, nimma choice chennagide! Everyday Cotton Kurti tumba soft iruttade — machine wash easy. Size helidare suggest madtene! 😊"),
        ("whatsapp", "customer", "Size M ideya?"),
        ("whatsapp", "agent",    "Howdu, M size available ide. ₹699 matra — free delivery ₹1,499 mele. Palazzo Set jote tagondu nodi, match aguttade!"),
    ],
    "DEMO_ROHAN": [
        ("shop",     "system",   "Customer purchased 'Mountain Wool Jacket' (₹3,299)"),
        ("shop",     "system",   "Customer wishlisted 'Formal Charcoal Blazer'"),
        ("email_support", "customer", "Hi, the Mountain Wool Jacket I ordered arrived with a torn pocket. Order #EK-8821."),
        ("email_support", "agent",    "Hi Rohan! We're really sorry about the damaged jacket — that's not acceptable. We'll dispatch a replacement within 24 hours and arrange a pickup for the damaged one. No need to return it yourself."),
        ("whatsapp", "customer", "Has the replacement been dispatched yet?"),
        ("whatsapp", "agent",    "Hi Rohan! Yes, your replacement Mountain Wool Jacket was dispatched this morning via BlueDart — tracking ID BD9923441. Should arrive by tomorrow evening! 🎉"),
        ("whatsapp", "customer", "Thanks! Also interested in the Formal Blazer for a wedding"),
        ("whatsapp", "agent",    "Great choice for a wedding! The Formal Charcoal Blazer at ₹4,999 pairs beautifully with the Nehru Jacket — Maroon Silk if you want a complete look. Want me to style a full outfit?"),
    ],
    "DEMO_ARJUN": [
        ("shop",     "system",   "Customer added 'Mumbai Blues Jersey' (₹1,199) to cart"),
        ("shop",     "system",   "Customer added 'Unisex IPL Fan Jersey' (₹999) to cart"),
        ("whatsapp", "customer", "IPL jersey ki size guide cheppagalaru?"),
        ("whatsapp", "agent",    "Arjun garu! IPL jerseys regular fit lo untayi — meeru vestu size ey vestaru adi same work avutundi. M = 38\", L = 40\", XL = 42\". Meeru ekkuva physical ga active ga untara? Adhi batti choose cheyandi! 🏏"),
        ("whatsapp", "customer", "L size correct avutundi. Cart lo unnayani checkout cheyyadam ela?"),
        ("whatsapp", "agent",    "Cart lo products unnayi — shop tab lo 'Checkout' button click cheyandi. COD, UPI, cards anni accept chestamu. Delivery Hyderabad ki 3-4 days!"),
        ("email_support", "customer", "Can I get both jerseys delivered before the IPL final on Sunday?"),
        ("email_support", "agent",    "Hi Arjun! Express delivery booked — both jerseys will arrive by Saturday evening. Tracking will be sent via SMS. Enjoy the final! 🏆"),
    ],
    "DEMO_ANITA": [
        ("shop",     "system",   "Customer viewed 'Office Formal Co-ord' (popular item)"),
        ("shop",     "system",   "Customer wishlisted 'Western Jumpsuit — Black'"),
        ("whatsapp", "customer", "Hi! Looking for office wear that's also party-ready"),
        ("whatsapp", "agent",    "Hi Anita! Perfect ask — our Office Formal Co-ord in navy does double duty beautifully. Swap the blazer for the Party Clutch — Sequin and you're set for after-work events! 💼✨"),
        ("whatsapp", "customer", "What sizes do you have in the co-ord?"),
        ("whatsapp", "agent",    "The Office Formal Co-ord runs from XS to XXL. Based on your profile, M or L would be ideal. Free returns if the fit isn't right!"),
        ("email_support", "customer", "Do you have any upcoming sales? I want to buy 2-3 items"),
        ("email_support", "agent",    "Hi Anita! Our members get early access to our End-of-Season sale starting next week — up to 40% off on select western wear. I've added you to the early-access list! 🎉"),
    ],
    "DEMO_PRIYA": [
        ("shop",     "system",   "Customer added 'Navratri Chaniya Choli' (₹2,799) to cart"),
        ("shop",     "system",   "Customer wishlisted 'Festive Juttis — Embroidered'"),
        ("whatsapp", "customer", "Navratri-ku chaniya choli colour options enna irukku?"),
        ("whatsapp", "agent",    "Priya! Navratri Chaniya Choli-la deep red, royal blue, emerald green ellam irukku — festive mood-ku super match agum! Juttis-oda combination perfect-a irukkum. Size nu sollunga, stock check pannuren! 💃"),
        ("whatsapp", "customer", "Red colour S size vendum"),
        ("whatsapp", "agent",    "Red — S size available! ₹2,799 + free delivery Chennai-ku 3 days la. Cart la irukkura item-a checkout pannunga — Navratri-ku ready-a irukkanum! 🪔"),
        ("email_support", "customer", "Is the chaniya choli stitched or unstitched? I want to confirm before paying"),
        ("email_support", "agent",    "Hi Priya! The Navratri Chaniya Choli is fully stitched and ready to wear. The blouse runs true to size — your S size order is confirmed. Shipping by tomorrow!"),
    ],
    "DEMO_VIKRAM": [
        ("shop",     "system",   "Customer added 'Royal Diwali Kurta Set' (₹1,899) to cart"),
        ("shop",     "system",   "Customer added 'Wedding Sherwani — Ivory' (₹6,499) to cart"),
        ("whatsapp", "customer", "Majha lagnasar sherwaani baghaycha ahe, suggest kara"),
        ("whatsapp", "agent",    "Vikram bhai! Wedding la Wedding Sherwani — Ivory ekdum perfect disel — heavy embroidery, premium fabric. ₹6,499 la milel. Mendhiratla Nehru Jacket — Maroon Silk pan baghaa, combination zabardast disel! 🤵"),
        ("whatsapp", "customer", "Maap schedule ahe next month. Kitna diwas delivery la lagel?"),
        ("whatsapp", "agent",    "Pune la 3-4 business days lagtat standard delivery la. Ek mahina aahe time — aaram se milel! Express delivery pan available aahe 2 din la ₹99 extra."),
        ("email_support", "customer", "I need the sherwani altered — can you provide alteration service?"),
        ("email_support", "agent",    "Hi Vikram! We partner with local tailors in Pune for free minor alterations. Once your sherwani arrives, WhatsApp us the details and we'll coordinate the appointment!"),
    ],
    "DEMO_FARHAN": [
        ("shop",     "system",   "Customer wishlisted 'Royal Diwali Kurta Set'"),
        ("shop",     "system",   "Customer wishlisted 'Festive Linen Kurta'"),
        ("whatsapp", "customer", "Eid ke liye kuch ethnic mila? White ya cream color prefer karta hun"),
        ("whatsapp", "agent",    "Farhan bhai! Eid ke liye Festive Linen Kurta bilkul perfect rahega — cream color mein available hai, light fabric, comfortable pura din. ₹1,299 mein. Mojari footwear ke saath bahut accha lagega! 🌙"),
        ("whatsapp", "customer", "XL size available hai?"),
        ("whatsapp", "agent",    "Haan, XL available hai! Lucknow ke liye 3-4 din mein delivery. Ek kaam karo — cart mein add karo, checkout par COD bhi available hai!"),
        ("email_support", "customer", "Can I gift wrap this for Eid? Need it by Friday"),
        ("email_support", "agent",    "Hi Farhan! Yes, gift wrapping available at ₹49 extra — add it at checkout. Order by tomorrow noon for guaranteed Friday delivery via express shipping. Eid Mubarak in advance! 🎁"),
    ],
    "DEMO_MEERA": [
        ("shop",     "system",   "Customer viewed 'Durga Puja Tant Saree' (popular item)"),
        ("shop",     "system",   "Customer viewed 'Banarasi Silk Saree' (popular item)"),
        ("whatsapp", "customer", "Durga Puja-r jonyo saree dekhate chai, ki ache?"),
        ("whatsapp", "agent",    "Meera di! Durga Puja-r jonyo Tant Saree ekdom perfect — authentic Bengali weave, comfortable, festive look. Banarasi Silk Saree o ache — ektu heavy but gorgeous! Price ₹1,299 theke ₹5,999. Ki budget matha-y rakha ache? 🥻"),
        ("whatsapp", "customer", "2000 er modhye kicchu ache?"),
        ("whatsapp", "agent",    "Haan! Durga Puja Tant Saree ₹1,799 te pawa jabe — Puja-r atmosphere-e darun lagbe. Festive Juttis jog dile complete look hobe! Kolkata-te 2-3 diner modhye delivery."),
        ("email_support", "customer", "Do you have blouse stitching service for the saree?"),
        ("email_support", "agent",    "Hi Meera! Yes, custom blouse stitching is available — select 'Custom Blouse' at checkout and upload your measurements. Delivered ready-to-wear. Takes 1-2 extra days."),
    ],
    "DEMO_RAHUL": [
        ("shop",     "system",   "Customer viewed 'Navratri Chaniya Choli' (popular item)"),
        ("shop",     "system",   "Customer viewed 'Everyday Cotton Kurti' (popular item)"),
        ("whatsapp", "customer", "Navratri ma wife mate chaniya choli nu gift karvu che, suggestion apo"),
        ("whatsapp", "agent",    "Rahul bhai! Navratri Chaniya Choli bilkul perfect gift che — bright colours ma avse, fully stitched. Size jano cho? Ahmedabad ma 2-3 diwas ma pahochse! 💃"),
        ("whatsapp", "customer", "Size M hase wife nu. Price su che?"),
        ("whatsapp", "agent",    "M size available che ₹2,799 ma. Gift wrap pan kari sakiye ₹49 ma — Navratri nu surprise perfect rahese! Garba night pehla pahonchi jayse! 🪔"),
        ("email_support", "customer", "My wife saw the Palazzo Set online — is that included in any current offer?"),
        ("email_support", "agent",    "Hi Rahul! The Breezy Palazzo Set is currently in our 'Summer Clearance' at 15% off — ₹1,019 instead of ₹1,199. Valid till end of month. Add it to cart and the discount applies automatically!"),
    ],
}


def make_demo_personas(seed: int = C.SEED) -> pd.DataFrame:
    """Fixed, named personas the judge actually shops/chats as in the live
    demo. They use the SAME ground-truth formulas as the synthetic
    population so the causal model and the proof ledger treat them exactly
    like any other addressable customer -- just with a stable identity that
    persists across the Shop and WhatsApp tabs.
    """
    rng = np.random.default_rng(seed + 7)
    rows = []
    for p in DEMO_PERSONAS:
        seg_purchase_offset = {"bargain_hunter": -0.4, "loyalist": 0.5, "browser": -0.2, "high_intent": 0.8}
        logit_p0 = (-0.9 + seg_purchase_offset[p["segment"]]
                    + 1.2 * (p["engagement_propensity"] - 0.5)
                    - 0.3 * (p["price_sensitivity"] - 0.5))
        p0 = float(_sigmoid(np.array([logit_p0]))[0])
        row = {
            **p,
            "reached_consideration": True, "reached_intent": True,
            "reached_purchase": False, "reached_retention": False,
            "assigned_treatment": "control", "converted": False,
            "p0": p0,
        }
        # ensure preferred_tags is always present as a string
        if "preferred_tags" not in row:
            row["preferred_tags"] = ""
        # strip extra persona fields that aren't in the synthetic DataFrame schema
        for extra in ("preferred_language", "city"):
            row.pop(extra, None)
        for k in C.INTERVENTION_KEYS:
            tau = float(true_tau(k, np.array([p["segment"]]), np.array([p["price_sensitivity"]]))[0])
            row[f"p1_{k}"] = float(np.clip(p0 + tau, 0.0, 0.97))
        rows.append(row)
    return pd.DataFrame(rows)


# Pre-seeded cart / wishlist state — {customer_id: {"cart": [pid,...], "wishlist": [pid,...]}}
DEMO_SHOP_SEEDS: dict[str, dict[str, list[str]]] = {
    "DEMO_AANYA":   {"cart":     ["p_cf3b1da630"],          "wishlist": ["p_5f9e8a413c"]},  # Diwali Kurta + Anarkali
    "DEMO_KAVITHA": {"cart":     ["p_37c16f7dcb"],          "wishlist": ["p_033605c8ce"]},  # Palazzo + Cotton Kurti
    "DEMO_ROHAN":   {"cart":     [],                        "wishlist": ["p_e738cd833e", "p_fd3e5dfcb3"]},  # Blazer + Nehru
    "DEMO_ARJUN":   {"cart":     ["p_5576925118","p_a8e0ddb903"], "wishlist": []},          # IPL jerseys
    "DEMO_ANITA":   {"cart":     [],                        "wishlist": ["p_ffb68bb629","p_424251e400"]},  # Jumpsuit + Co-ord
    "DEMO_PRIYA":   {"cart":     ["p_4fe6be5357"],          "wishlist": ["p_1c45ec454c"]},  # Chaniya + Juttis
    "DEMO_VIKRAM":  {"cart":     ["p_cf3b1da630","p_353bab86e8"], "wishlist": []},          # Kurta + Sherwani
    "DEMO_FARHAN":  {"cart":     [],                        "wishlist": ["p_5709710e0c","p_58de1f1607"]},  # Linen Kurta + Mojari
    "DEMO_MEERA":   {"cart":     [],                        "wishlist": ["p_ee49e5a3c3","p_3570ad2b3f"]},  # Tant + Banarasi
    "DEMO_RAHUL":   {"cart":     [],                        "wishlist": ["p_4fe6be5357","p_37c16f7dcb"]},  # Chaniya + Palazzo
}


def build_event_timeline(customers: pd.DataFrame, seed: int = C.SEED) -> pd.DataFrame:
    """Turn the static table into a chronological stream of journey events,
    one event per customer per stage actually reached, with a synthetic
    timestamp -- this is what the LiveSimulator replays instead of a batch.
    """
    rng = np.random.default_rng(seed + 1)
    rows = []
    base_minutes = 0
    # Only customers who reach Intent are interesting for the agent loop --
    # they're the addressable, at-risk pool (mirrors the original's "pool").
    pool = customers[customers.reached_intent].reset_index(drop=True)
    order = rng.permutation(len(pool))
    for rank, idx in enumerate(order):
        row = pool.iloc[idx]
        ts = base_minutes + rank * rng.uniform(0.4, 2.5)
        rows.append({
            "ts_min": ts,
            "customer_id": row.customer_id,
            "event": "reached_intent_no_purchase" if not row.reached_purchase else "reached_purchase",
        })
    out = pd.DataFrame(rows).sort_values("ts_min").reset_index(drop=True)
    return out
