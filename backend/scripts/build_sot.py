"""Build the source-of-truth (SOT) datasets used by scripts/discovery_eval.py.

Usage (from backend/):
    venv/Scripts/python.exe scripts/build_sot.py [--domains fintech,saas,ecommerce] [--n 1500]

Writes eval_data/sot/<domain>.json:
    {"domain", "source", "topics": [{"id", "description", "share", "rare"}], "rows": [{"text", "topics"}]}
and eval_data/sot/<domain>_spotcheck.md (20 random rows for a human to check).

- fintech:   real customer queries from Banking77 (PolyAI, CC BY 4.0). Its 77 intents are grouped
             into 12 product areas (GROUPS below); rows are sampled to the shares in SHARES so three
             areas are rare (~1%). Labels are human-made; no model is involved.
- saas:      synthetic feedback about a project-management SaaS, generated per planted topic.
- ecommerce: synthetic feedback about an online shopping app, generated per planted topic.

Synthetic rows are checked by a second, different model (VERIFY_* env vars, e.g. gpt-4.1-mini):
it tags each comment against the topic list blind, and a row is kept only when its tags equal the
planted topics.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.infrastructure.llm import UsageContext, complete  # noqa: E402

DATA = Path(__file__).resolve().parents[1] / "eval_data"
SOT_DIR = DATA / "sot"

# Share schedule for 9 common + 3 rare topics (sums to 1.0).
COMMON_SHARES = [0.13, 0.13, 0.12, 0.11, 0.11, 0.11, 0.10, 0.08, 0.08]
RARE_SHARE = 0.01

# --- fintech (Banking77) ----------------------------------------------------------------------------

BANKING77_LABELS = [
    "activate_my_card", "age_limit", "apple_pay_or_google_pay", "atm_support", "automatic_top_up",
    "balance_not_updated_after_bank_transfer", "balance_not_updated_after_cheque_or_cash_deposit",
    "beneficiary_not_allowed", "cancel_transfer", "card_about_to_expire", "card_acceptance", "card_arrival",
    "card_delivery_estimate", "card_linking", "card_not_working", "card_payment_fee_charged",
    "card_payment_not_recognised", "card_payment_wrong_exchange_rate", "card_swallowed",
    "cash_withdrawal_charge", "cash_withdrawal_not_recognised", "change_pin", "compromised_card",
    "contactless_not_working", "country_support", "declined_card_payment", "declined_cash_withdrawal",
    "declined_transfer", "direct_debit_payment_not_recognised", "disposable_card_limits",
    "edit_personal_details", "exchange_charge", "exchange_rate", "exchange_via_app",
    "extra_charge_on_statement", "failed_transfer", "fiat_currency_support", "get_disposable_virtual_card",
    "get_physical_card", "getting_spare_card", "getting_virtual_card", "lost_or_stolen_card",
    "lost_or_stolen_phone", "order_physical_card", "passcode_forgotten", "pending_card_payment",
    "pending_cash_withdrawal", "pending_top_up", "pending_transfer", "pin_blocked", "receiving_money",
    "Refund_not_showing_up", "request_refund", "reverted_card_payment?", "supported_cards_and_currencies",
    "terminate_account", "top_up_by_bank_transfer_charge", "top_up_by_card_charge",
    "top_up_by_cash_or_cheque", "top_up_failed", "top_up_limits", "top_up_reverted", "topping_up_by_card",
    "transaction_charged_twice", "transfer_fee_charged", "transfer_into_account",
    "transfer_not_received_by_recipient", "transfer_timing", "unable_to_verify_identity",
    "verify_my_identity", "verify_source_of_funds", "verify_top_up", "virtual_card_not_working",
    "visa_or_mastercard", "why_verify_identity", "wrong_amount_of_cash_received",
    "wrong_exchange_rate_for_cash_withdrawal",
]

# (group id, description, Banking77 intents). Order = share order; the last three are rare.
GROUPS = [
    ("transfers", "Bank transfers: pending, failed, declined, cancelled or not received", [
        "balance_not_updated_after_bank_transfer", "beneficiary_not_allowed", "cancel_transfer",
        "declined_transfer", "failed_transfer", "pending_transfer", "receiving_money", "transfer_into_account",
        "transfer_not_received_by_recipient", "transfer_timing"]),
    ("card_payments", "Card payments: declined, pending, unrecognised, charged twice, contactless/wallet", [
        "apple_pay_or_google_pay", "card_acceptance", "card_not_working", "contactless_not_working",
        "declined_card_payment", "pending_card_payment", "card_payment_not_recognised",
        "reverted_card_payment?", "transaction_charged_twice", "direct_debit_payment_not_recognised"]),
    ("top_up", "Topping up the account: failed, pending, reverted, limits, by card/cash/cheque, which cards work", [
        "automatic_top_up", "pending_top_up", "top_up_by_cash_or_cheque", "top_up_failed", "top_up_limits",
        "top_up_reverted", "topping_up_by_card", "verify_top_up",
        "balance_not_updated_after_cheque_or_cash_deposit", "supported_cards_and_currencies"]),
    ("card_delivery", "Getting a physical card: ordering, delivery, arrival, activation, expiry, linking", [
        "activate_my_card", "card_arrival", "card_delivery_estimate", "get_physical_card", "order_physical_card",
        "getting_spare_card", "card_about_to_expire", "card_linking", "visa_or_mastercard"]),
    ("fees", "Fees and charges on payments, transfers, top-ups and withdrawals", [
        "card_payment_fee_charged", "cash_withdrawal_charge", "extra_charge_on_statement",
        "top_up_by_bank_transfer_charge", "top_up_by_card_charge", "transfer_fee_charged", "exchange_charge"]),
    ("card_security", "Card and account security: lost/stolen/compromised card or phone, PIN, passcode", [
        "lost_or_stolen_card", "compromised_card", "card_swallowed", "change_pin", "pin_blocked",
        "lost_or_stolen_phone", "passcode_forgotten"]),
    ("identity_verification", "Identity verification: verifying identity or source of funds, age limit", [
        "unable_to_verify_identity", "verify_my_identity", "verify_source_of_funds", "why_verify_identity",
        "age_limit"]),
    ("exchange_rates", "Currency exchange: exchange rates, exchanging in the app, fiat currencies held", [
        "card_payment_wrong_exchange_rate", "exchange_rate", "exchange_via_app", "fiat_currency_support",
        "wrong_exchange_rate_for_cash_withdrawal"]),
    ("cash_atm", "Cash withdrawals at ATMs: declined, pending, wrong amount, unrecognised", [
        "atm_support", "cash_withdrawal_not_recognised", "declined_cash_withdrawal", "pending_cash_withdrawal",
        "wrong_amount_of_cash_received"]),
    # rare
    ("virtual_cards", "Virtual and disposable cards: getting one, limits, not working", [
        "get_disposable_virtual_card", "getting_virtual_card", "virtual_card_not_working",
        "disposable_card_limits"]),
    ("refunds", "Refunds: requesting a refund, refund not showing up", [
        "Refund_not_showing_up", "request_refund"]),
    ("account_management", "Account management: editing personal details, closing the account, countries", [
        "edit_personal_details", "terminate_account", "country_support"]),
]


def build_fintech(n: int) -> dict:
    import pandas as pd

    frames = [pd.read_parquet(DATA / "banking77" / f) for f in ("train.parquet", "test.parquet")]
    df = pd.concat(frames, ignore_index=True)
    intent_to_group = {intent: gid for gid, _, intents in GROUPS for intent in intents}
    grouped = [label for _, _, intents in GROUPS for label in intents]
    assert sorted(grouped) == sorted(BANKING77_LABELS), "every Banking77 intent must be in exactly one group"

    df["intent"] = df["label"].map(lambda i: BANKING77_LABELS[i])
    df["group"] = df["intent"].map(intent_to_group)
    df = df.drop_duplicates("text")
    rng = random.Random(7)
    shares = COMMON_SHARES + [RARE_SHARE] * 3
    rows, topics = [], []
    for (gid, desc, _), share in zip(GROUPS, shares):
        pool = df[df["group"] == gid]
        want = round(n * share)
        if len(pool) < want:
            raise SystemExit(f"{gid}: only {len(pool)} queries, need {want}")
        picked = pool.sample(n=want, random_state=rng.randrange(10**6))
        rows += [{"text": t, "topics": [gid], "intent": i} for t, i in zip(picked["text"], picked["intent"])]
        topics.append({"id": gid, "description": desc, "share": share, "rare": share == RARE_SHARE})
    rng.shuffle(rows)
    return {
        "domain": "fintech",
        "source": "Banking77 (PolyAI, CC BY 4.0), 77 human-labelled intents grouped into 12 product areas",
        "topics": topics,
        "rows": rows,
    }


# --- synthetic (saas, ecommerce) ------------------------------------------------------------------

SYNTHETIC = {
    "saas": {
        "product": "a team project-management SaaS tool (web and mobile)",
        "topics": [
            ("login_sso", "Login and SSO: password reset fails, Google/Okta single sign-on errors, getting logged out, 2FA problems"),
            ("performance", "Performance: slow page loads, lag when opening boards, timeouts, app feels sluggish"),
            ("notifications", "Notifications: too many emails, missing alerts, notification settings ignored, duplicate pings"),
            ("search", "Search: cannot find tasks, irrelevant results, search misses comments or attachments"),
            ("integrations", "Integrations: Slack, GitHub or Google Drive sync breaks, webhooks fail, integration disconnects"),
            ("mobile_app", "Mobile app: crashes on phone, features missing compared to the web app, mobile UI clunky"),
            ("billing_pricing", "Billing and pricing: seat price too high, plan limits, confusing invoices, charged after cancelling"),
            ("permissions", "Permissions and roles: guests see too much, cannot restrict editing, admin role confusing"),
            ("reporting", "Reporting and dashboards: charts wrong, cannot customise dashboards, CSV/PDF report export broken"),
            ("api_limits", "Public API and rate limits: API rate limits too strict, missing API endpoints, API docs outdated"),
            ("accessibility", "Accessibility: screen reader does not work, keyboard navigation broken, poor colour contrast"),
            ("offline_mode", "Offline mode: cannot work without internet, changes lost when connection drops, no offline sync"),
        ],
    },
    "ecommerce": {
        "product": "an online shopping app and website (marketplace selling clothes, electronics and home goods)",
        "topics": [
            ("delivery", "Delivery: late or delayed parcels, tracking not updating, courier left parcel in wrong place"),
            ("returns_refunds", "Returns and refunds: return process difficult, return label problems, refund takes too long"),
            ("product_quality", "Product quality: item looks different from photos, damaged or defective, poor material, wrong sizing"),
            ("checkout_payment", "Checkout and payment: payment fails at checkout, coupon or promo code not applying, card declined"),
            ("customer_support", "Customer support: chatbot useless, no reply to emails, long waits, agents unhelpful"),
            ("search_browse", "Search and browsing: cannot find products, filters and sorting broken, irrelevant results"),
            ("order_problems", "Order problems: wrong item sent, items missing from the order, order cancelled without reason"),
            ("app_performance", "App performance: app crashes, pages slow to load, cart empties itself, app freezes"),
            ("pricing_fees", "Pricing and fees: hidden fees, delivery charge too high, price changes between cart and checkout"),
            ("gift_cards", "Gift cards: gift card balance not applied, cannot redeem gift card, gift card code invalid"),
            ("fake_reviews", "Product reviews: reviews look fake or paid, cannot post a review, my review was removed"),
            ("account_security", "Account security: account hacked, orders placed that I did not make, cannot enable 2FA"),
        ],
    },
}

GEN_SYSTEM = (
    "You write realistic customer feedback about {product}, as found in app-store reviews, review "
    "sites, support tickets and NPS surveys. Vary length (5-60 words), tone, style, spelling "
    "mistakes, and sentiment (mostly negative, some neutral or positive). Never name the topic "
    "category itself; write as a customer would. Do not number them. Respond as JSON: "
    "{{\"comments\": [\"...\"]}}."
)


def _gen_batch(product: str, descs: list[str], avoid: list[str], count: int, seed: int) -> list[str]:
    about = " AND ".join(descs)
    extra = " Each review must clearly mention BOTH subjects." if len(descs) > 1 else ""
    user = (
        f"Write {count} different reviews about: {about}.{extra} Stay on that subject only: do not "
        f"complain about or praise anything else, in particular not: {'; '.join(avoid)}. "
        f"Variation seed: {seed}."
    )
    for _ in range(3):
        try:
            result = complete(
                [{"role": "system", "content": GEN_SYSTEM.format(product=product)}, {"role": "user", "content": user}],
                context=UsageContext(task_type="sot_generate"), max_tokens=6000, json_mode=True,
                reasoning_effort="low",
            )
            comments = json.loads(result.text).get("comments", [])
            return [c.strip() for c in comments if isinstance(c, str) and c.strip()][:count]
        except Exception as exc:  # noqa: BLE001 - retry generation on any failure
            print("  generation retry:", str(exc)[:120])
    return []


def _verifier():
    from openai import AzureOpenAI

    endpoint, key = os.environ.get("VERIFY_ENDPOINT"), os.environ.get("VERIFY_API_KEY")
    if not endpoint or not key:
        raise SystemExit("Set VERIFY_ENDPOINT, VERIFY_API_KEY (and optionally VERIFY_DEPLOYMENT)")
    client = AzureOpenAI(azure_endpoint=endpoint, api_key=key, api_version="2025-04-01-preview")
    return client, os.environ.get("VERIFY_DEPLOYMENT", "gpt-4.1-mini")


VERIFY_SYSTEM = (
    "You label customer feedback. For each numbered comment, list every topic id from the list "
    "below that the comment is clearly about (usually one, sometimes two). Use only the ids given. "
    "Respond as JSON: {\"labels\": {\"<number>\": [\"topic_id\", ...]}}.\n\nTopics:\n"
)


def _verify_batch(client, deployment: str, topic_list: str, texts: list[str]) -> list[list[str]]:
    numbered = "\n".join(f"{i}. {t}" for i, t in enumerate(texts, 1))
    for _ in range(3):
        try:
            resp = client.chat.completions.create(
                model=deployment, temperature=0, response_format={"type": "json_object"},
                messages=[{"role": "system", "content": VERIFY_SYSTEM + topic_list},
                          {"role": "user", "content": numbered}],
            )
            labels = json.loads(resp.choices[0].message.content).get("labels", {})
            return [sorted(set(labels.get(str(i), []))) for i in range(1, len(texts) + 1)]
        except Exception as exc:  # noqa: BLE001 - retry verification on any failure
            print("  verify retry:", str(exc)[:120])
    return [[] for _ in texts]


def build_synthetic(domain: str, n: int) -> dict:
    spec = SYNTHETIC[domain]
    topics = spec["topics"]
    desc = dict(topics)
    shares = COMMON_SHARES + [RARE_SHARE] * 3
    rare = {tid for (tid, _), s in zip(topics, shares) if s == RARE_SHARE}
    rng = random.Random(7)

    # Rare topics get extra generated rows so ~share*n survive verification.
    single_n = int(n * 0.85)
    jobs: list[tuple[tuple[str, ...], int]] = []
    for (tid, _), share in zip(topics, shares):
        total = max(15, round(single_n * share * 1.15))
        while total > 0:
            jobs.append(((tid,), min(20, total)))
            total -= 20
    common = [tid for tid, _ in topics if tid not in rare]
    pairs_n = round((n - single_n) * 1.3)
    while pairs_n > 0:
        jobs.append((tuple(rng.sample(common, 2)), min(10, pairs_n)))
        pairs_n -= 10

    print(f"[{domain}] generating in {len(jobs)} calls...")
    generated: list[dict] = []
    with ThreadPoolExecutor(max_workers=16) as pool:
        futures = [
            (t, pool.submit(_gen_batch, spec["product"], [desc[x] for x in t],
                            [desc[x].split(":")[0] for x in desc if x not in t], c, i))
            for i, (t, c) in enumerate(jobs)
        ]
        for t, fut in futures:
            generated += [{"text": text, "topics": sorted(t)} for text in fut.result()]
    print(f"[{domain}] generated {len(generated)}; verifying...")

    client, deployment = _verifier()
    topic_list = "\n".join(f"- {tid}: {d}" for tid, d in topics)
    batches = [generated[i:i + 20] for i in range(0, len(generated), 20)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        verdicts = list(pool.map(lambda b: _verify_batch(client, deployment, topic_list, [r["text"] for r in b]), batches))
    kept, dropped = [], []
    for batch, labels in zip(batches, verdicts):
        for row, got in zip(batch, labels):
            (kept if got == row["topics"] else dropped).append({**row, "verifier": got})
    print(f"[{domain}] kept {len(kept)}, dropped {len(dropped)} ({len(dropped) / max(1, len(generated)):.0%})")

    # Trim each planted topic (and the pair pool) back to its target share.
    rng.shuffle(kept)
    rows, used = [], set()
    for (tid, _), share in zip(topics, shares):
        want = round(single_n * share)
        picks = [r for r in kept if r["topics"] == [tid]][:want]
        if len(picks) < want:
            print(f"  WARNING {tid}: only {len(picks)}/{want} verified rows")
        rows += picks
    pairs = [r for r in kept if len(r["topics"]) == 2][: n - single_n]
    rows += pairs
    rows = [{"text": r["text"], "topics": r["topics"]} for r in rows]
    rng.shuffle(rows)
    return {
        "domain": domain,
        "source": f"Synthetic ({spec['product']}), generated by gpt-5-mini, verified blind by {deployment}",
        "topics": [{"id": tid, "description": d, "share": s, "rare": tid in rare} for (tid, d), s in zip(topics, shares)],
        "rows": rows,
        "verification": {"generated": len(generated), "kept": len(kept), "dropped": len(dropped),
                         "dropped": dropped},
    }


def write(sot: dict) -> None:
    SOT_DIR.mkdir(parents=True, exist_ok=True)
    path = SOT_DIR / f"{sot['domain']}.json"
    path.write_text(json.dumps(sot, indent=1, ensure_ascii=False), encoding="utf-8")
    sample = random.Random(1).sample(sot["rows"], min(20, len(sot["rows"])))
    lines = [f"# {sot['domain']} spot check", "", sot["source"], "", "| # | comment | answer |", "|---|---|---|"]
    lines += [f"| {i} | {r['text'].replace('|', '/').replace(chr(10), ' ')} | {', '.join(r['topics'])} |"
              for i, r in enumerate(sample, 1)]
    (SOT_DIR / f"{sot['domain']}_spotcheck.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    counts: dict[str, int] = {}
    for r in sot["rows"]:
        for t in r["topics"]:
            counts[t] = counts.get(t, 0) + 1
    print(f"[{sot['domain']}] {len(sot['rows'])} rows -> {path}")
    print("   ", ", ".join(f"{t}={c}" for t, c in sorted(counts.items(), key=lambda x: -x[1])))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--domains", default="fintech,saas,ecommerce")
    parser.add_argument("--n", type=int, default=1500)
    args = parser.parse_args()
    for domain in args.domains.split(","):
        write(build_fintech(args.n) if domain == "fintech" else build_synthetic(domain, args.n))


if __name__ == "__main__":
    main()
