"""Build the `interview_docx` evaluation dataset.

B2B CRM product, customer-research interview notes in a Word document:
title, one heading per interview, a short context line, then one customer
statement per paragraph or bullet.  Title/headings/context lines are noise
(is_feedback: false).  Writes input.docx and labels.json next to this script.

Run:  ../../../.venv/Scripts/python.exe build.py
"""
from __future__ import annotations

import json
import random
from collections import Counter
from pathlib import Path

from docx import Document
from docx.shared import Pt, RGBColor

SEED = 20261107
HERE = Path(__file__).resolve().parent
TARGET = 200

TAXONOMY = [
    ("Pipeline & Deals", "deal pipeline board, stages, deal records, quotes, forecasting inputs"),
    ("Contacts & Accounts", "contact/company records, households/hierarchies, dedupe, search, enrichment, timeline"),
    ("Email & Calendar Sync", "Gmail/Outlook/M365 sync, shared inboxes, templates, tracking, calendar booking"),
    ("Reporting & Dashboards", "reports, dashboards, forecasts, scheduled reports, analytics accuracy"),
    ("Mobile App", "iOS/Android/iPad app features, offline use, field usability"),
    ("Integrations & API", "third-party integrations (Slack, Zapier, ERP, BI, etc.), API, webhooks"),
    ("Data Import & Export", "CSV/spreadsheet import, migration, field mapping, data export"),
    ("Permissions & Roles", "user roles, field/record-level access, territories, audit"),
    ("Pricing & Billing", "seat pricing, plan tiers, renewals, price increases, invoices"),
    ("Customer Support", "support tickets, chat, CSMs, onboarding specialists, incident communication"),
    ("Performance & Reliability", "speed, timeouts, uptime, outages, scalability"),
    ("Ease of Use & Admin", "learning curve, onboarding, admin setup, notifications, general usability"),
    ("Automation & Workflows", "workflow rules, reminders, tasks, assignment rules, sequences logic"),
]

CODES = {
    "PL": "Pipeline & Deals", "CT": "Contacts & Accounts", "EM": "Email & Calendar Sync",
    "RP": "Reporting & Dashboards", "MO": "Mobile App", "IG": "Integrations & API",
    "DI": "Data Import & Export", "PM": "Permissions & Roles", "PB": "Pricing & Billing",
    "SP": "Customer Support", "PF": "Performance & Reliability", "UX": "Ease of Use & Admin",
    "AW": "Automation & Workflows",
}
SENT = {"p": "positive", "n": "negative", "u": "neutral"}

# ---------------------------------------------------------------------------
# Hand-written interview notes.  Line kinds:
#   #  document title            (noise)
#   ## interview heading         (noise)
#   @  context line              (noise)
#   -  statement as a bullet     text || CODE:s ...
#   *  statement as a paragraph  text || CODE:s ...
# ---------------------------------------------------------------------------
NOTES = r"""
# Customer Discovery Interviews — CRM Q3/Q4 2026 (synthesis notes)
## Interview 3 — Ops Manager, logistics company
@ Date: 2 Sep 2026 · Zoom · 50 min · customer since 2024, 18 seats
- Uses the pipeline mostly to track freight contracts coming up for renewal, not classic sales deals. || PL:u
- “Honestly the pipeline board is the one thing my team opens every morning. Drag a card, done.” || PL:p
- Custom deal stages took her about 20 minutes to set up; she expected it to take a week. || PL:p UX:p
- “Email sync is where it falls apart for us. Half my dispatchers’ threads with shippers never show up on the contact.” || EM:n
- Thinks the sync gap is because the shared ops@ mailbox isn’t supported — none of the shipper replies go there anymore since they moved to it in June. || EM:n
- “I can’t get a report of deals by lane — like Chicago to Dallas — without exporting to Excel.” || RP:n
- Exports to Excel every Friday and spends ~2 hours building the weekly ops review by hand. || RP:n
- “The mobile app is fine for looking up a phone number. That’s about all I trust it for.” || MO:n
- Drivers’ managers can see contract values they shouldn’t; she wants field-level permissions. || PM:n
- “We had 11,000 contacts in a spreadsheet. The import choked on anything over 5,000 rows, so I split it into three files.” || DI:n
- The dedupe tool merged ~400 duplicate companies “mostly right” after the import — saved her a weekend of cleanup. || CT:p
- Support fixed the leftover duplicate mess with her over a screen share — “Priya was fantastic.” || SP:p
- Would pay more for a native TMS integration (mentioned McLeod and MercuryGate). || IG:u
- “Zapier holds the whole thing together with duct tape. If Zapier goes down, we’re blind.” || IG:n
- Contacts list gets slow after about 2pm Central — she assumes that’s peak US load. || PF:n
- Likes the activity timeline, but the Outlook auto-logged emails flood it so the actual call notes get buried. || CT:p EM:n
- “Tasks and reminders are good. I get a nudge when a contract is 60 days from expiry and that has saved us real money.” || AW:p
- Estimates they caught 3 renewals last quarter that they would have missed in the spreadsheet days. || AW:p PL:p
- Tagging contacts by region means creating a custom field for each region, which she calls “ridiculous for something this basic”. || CT:n
- “The pricing page is confusing. I still don’t know if my ops coordinators need a full seat or a ‘viewer’ seat.” || PB:n
- Paying for 18 seats; thinks 6 of them are basically read-only users. || PB:n
- “Dashboards look nice. I just can’t make them show what my team actually needs.” || RP:n
- Found the onboarding emails too generic; skipped them and learned from YouTube videos instead. || UX:n
- “Search across everything — that’s good. Type a phone number, get the company. Love that.” || CT:p UX:p
- The app logged her out twice during the call while she was sharing her screen. || PF:n
- Deal cards don’t show the next scheduled task, so on Monday mornings she clicks into every card to see what’s due. || PL:n
- “Before this we had a whiteboard and a shared spreadsheet that three people edited at once. Somebody would sort one column and not the others and we’d lose a week of updates. Now every contract has an owner, a stage and a next step, and when the CEO asks me ‘where are we with the Hendricks renewal’ I can answer in ten seconds from my phone.” || PL:p MO:p
- Renewal is in November; she says she’ll renew “unless the email thing stays broken”. || EM:n
- “Calendar sync with Outlook is solid, no complaints there.” || EM:p
- The Outlook add-in sidebar takes 5–6 seconds to load for each email. || EM:n PF:n
- “It’s a 7. Better than the spreadsheet, and the pipeline alone justifies it, but the reporting is a let-down.” || PL:p RP:n
- Automation rules are capped at 10 active on her plan and she’s already at 9. || AW:n PB:n
- “The new filters on the board are a big improvement, I can finally see just the contracts for one customer group.” || PL:p
## Interview 7 — VP Sales, Series B SaaS startup
@ Date: 9 Sep 2026 · Google Meet · 45 min · 22 AEs + 9 SDRs
* Moved from Salesforce 14 months ago, mostly for cost. || PB:u
* “We cut our CRM bill by about 60%. That’s not nothing at our stage. We did lose some reporting depth we had in Salesforce, though.” || PB:p RP:n
* “Forecasting is the reason I’d leave. The weighted forecast doesn’t let me override by rep, so if I know Jake’s $200k deal is really a 20% and not the 60% the stage says, I can’t tell the system that. So every Thursday I export, fix it in Sheets, and send the board a number your product has never seen. My numbers in here are fiction.” || RP:n PL:n
* Pipeline velocity report is “genuinely good” — he uses it in every board deck. || RP:p
* Wants stage-to-stage conversion broken out by lead source. || RP:u
* “My reps actually update their deals now, which never happened in Salesforce. It’s just less clicking.” || PL:p UX:p
* Kanban view gets sluggish past ~1,500 open deals; filters take 4–5 seconds to apply. || PF:n PL:n
* Gong integration works and reps like having calls in the CRM, but call summaries land on the contact, not the deal, so pipeline reviews miss the context. || IG:p PL:n
* “Slack notifications for closed-won are the most popular feature in the company. People wait for that ding.” || IG:p
* HubSpot → CRM sync overwrites the lead source field on every sync. || IG:n
* Needs territories — reps are fighting over accounts in EMEA and there’s no way to lock ownership. || PM:n
* “Round-robin assignment works okay but you can’t weight it, so the new reps get the same volume as my best closer.” || AW:n
* Sequence emails sent from the CRM land in spam more often than the same emails sent from Gmail directly — they ran a test on ~800 sends. || EM:n
* Two-way Gmail sync itself is “rock solid”. || EM:p
* Asked if API rate limits will go up; their nightly data warehouse sync hits the limit. || IG:n
* “Your support team answers fast but the first answer is always a help article link. I’ve read the article. That’s why I’m writing.” || SP:n
* Has had a named CSM since upgrading to Business and calls her “the best thing about the upgrade”. || SP:p
* Reps use the mobile app in the car after meetings to dictate notes. || MO:p
* “Voice-to-note on mobile is surprisingly accurate, even with my accent. But it only attaches to the contact, never the deal.” || MO:p PL:n
* The deal-rotting indicator (cards go red after X idle days) — “my managers love it”. || PL:p
* Seeing a deal’s stage history with timestamps means digging through the audit log, which he calls “archaeology”. || PL:n
* “Custom fields are getting out of hand — we have 140 on deals and no way to see which ones nobody uses.” || UX:n PL:n
* Price went up 18% at renewal; got it down to 9% after “a lot of back-and-forth”. || PB:n
* “Oh sure, I love that the ‘unlimited’ dashboards plan caps you at 25 dashboards. Very unlimited.” || RP:n PB:n
* Products & quotes is “fine for simple SKUs, useless for usage-based pricing”. || PL:n
* They use a third-party CPQ; getting line items into the deal means re-keying them by hand. || IG:n
* Duplicate detection on leads was good — flagged ~300 dupes during the migration. || CT:p
* “The migration from Salesforce was smoother than I expected. Your team did most of it for us over two weekends.” || DI:p SP:p
* Would consider the AI deal-scoring add-on if it explained why a deal scored low. || PL:u
* Uptime has been good — he remembers one outage in March, about 2 hours, but the status page said “all systems operational” for the first hour. || PF:p SP:n
* “If you fix forecasting, I’m a customer for life. Right now I’m a customer for this year.” || RP:n
* Rates it an 8 for reps and a 5 for leadership. || UX:p RP:n
* Pushed an automation change last month that re-assigned 400 leads by mistake; really wants a sandbox to test changes before they go live. || AW:n
* Wishes the board could show quota attainment per rep right next to their deals. || PL:u RP:u
## Interview 9 — Account Executive, independent insurance brokerage
@ Date: 16 Sep 2026 · phone · 35 min · 4-person agency, Iowa
- Eleven years in sales, four CRMs — calls this one “the least painful”. || UX:p
- “I live in the mobile app. I’m in clients’ kitchens half the day, not at a desk — and for the basics it’s great.” || MO:p
- The mobile app won’t let her edit custom fields like policy renewal date, so she has to wait until she’s back at a laptop. || MO:n
- “Offline mode would change my life. Half of rural Iowa has no signal and the app just spins.” || MO:n PF:n
- Click-to-call only works on desktop, so every call made from her phone gets logged manually. || MO:n
- “Contacts are great. I can see the husband, the wife, the kids’ cars, the house policy, everything on one record.” || CT:p
- Uses Accounts as households — a workaround, but it holds up well. || CT:p
- Can’t link one contact to two households, which is a real problem with divorced clients who share policies. || CT:n
- “Reminders are the whole game in insurance. The renewal reminders are good. Not great, good.” || AW:p
- Reminders ignore weekends — she got a Sunday reminder for a renewal that was due Saturday. || AW:n
- Email templates are easy to set up, but the template editor strips the formatting from her signature every time. || UX:p EM:n
- Doesn’t know whether she can see which templates get the best reply rates; asked if that exists. || RP:u
- “Pipeline? I don’t really do pipeline. I do renewals. The stages don’t fit how I work.” || PL:n
- She renamed the stages to Quote / Bound / Renewal Due / Renewed and says it works “okay-ish”. || PL:u
- “The deal board is built for people selling software. I sell renewals. Every year the same client comes back around, and in your system that’s a brand new deal I have to create by hand — re-enter the premium, re-pick the carrier, re-attach the documents. Multiply that by 600 households. That’s my whole January.” || PL:n AW:n
- “My manager pulls my numbers every Monday and they’re always wrong because the dashboard counts renewals as new business.” || RP:n
- Email sync through the mobile app lags — sometimes a client’s reply shows up 30 minutes after it hit her inbox. || EM:n MO:n
- Was still charged for a seat after leaving her previous agency; it took three emails to support to get it refunded. || PB:n SP:n
- “The support chat person was nice, I’ll give them that.” || SP:p
- Integration with the carrier rating tool (EZLynx) is something “everyone in the office” asks about. || IG:u
- Tried the AI email writer once: “it writes like a robot that went to business school”. || EM:n
- “I’d say the app is fast. Like, it’s never the thing slowing me down.” || PF:p
- The notes field on mobile doesn’t support bullet points, so her notes “turn into a wall of text”. || MO:n
- Has recommended it to two other independent agents — “but I warn them about the mobile app”. || UX:p MO:n
- Face ID login on the iPhone is “a small thing, but really nice”. || MO:p
- Thinks $49 per seat per month is fair “for what I use”. || PB:p
- Clients book renewal reviews through her calendar booking link now, which cut the back-and-forth “by a ton”. || EM:p
- “Sometimes I search a client by last name and get nothing, then I search the first name and there they are.” || CT:n
- Would like birthday reminders created automatically from the DOB field on the contact. || AW:u
- Her old book of business came in from a CSV and “just worked” — 2,300 contacts in about ten minutes. || DI:p
- “Honestly, if the mobile app had offline, I wouldn’t have a single big complaint.” || MO:n
- Merging two contact records lost the notes from one of them — a year of notes on a client, gone. || CT:n
- Asked if she can text clients from inside the CRM — “everybody texts now”. || IG:u
## Interview 12 — RevOps lead / CRM admin, industrial parts distributor
@ Date: 23 Sep 2026 · Teams · 60 min · 85 users across 4 branches
* “The admin settings are scattered all over the place. Pipeline settings in one menu, fields in another, automation somewhere else.” || UX:n
* Permission sets are too coarse — “it’s basically admin, manager, or user”. || PM:n
* Wants branch managers to see only their branch’s deals while still viewing company-wide reports; today it’s one or the other. || PM:n RP:n
* “The workflow builder is genuinely nice. Visual, readable — my non-technical managers can follow it.” || AW:p
* Workflow runs fail silently. He found out a rule had been broken for 3 weeks when a customer complained. || AW:n
* “Deal amounts don’t roll up from line items unless you trigger a recalculation. My reps forget, so the pipeline total is wrong by six figures some weeks.” || PL:n RP:n
* The Epicor ERP integration runs through middleware they built themselves — “it works but I’m the only one who knows how”. || IG:n
* “The API docs are excellent. Seriously, the best I’ve worked with.” || IG:p
* Webhooks occasionally fire twice, which has created duplicate orders in the ERP. || IG:n PF:n
* Bulk updates over ~10k records time out, so he batches them in chunks of 2,000. || PF:n
* “Import remembers my last field mapping, which is a small mercy.” || DI:p
* Import errors only give a row number, not what’s actually wrong with the row. || DI:n
* The audit log is good for compliance — “I can tell exactly who changed a price on a deal”. || PM:p
* The report builder is powerful, but it took him a full week to get comfortable with it. || RP:p UX:n
* “Joining data across objects — deals plus products plus contacts — is a nightmare. Usually I give up and use the BI connector.” || RP:n
* The Power BI connector only refreshes every 24 hours; he wants hourly. || IG:n
* Reps complain about the number of required fields — “that one’s on me, not you”. || UX:u
* “Outlook sync for 85 people was painful at rollout. About 15% of users had to be reconnected by hand after our Microsoft password policy change.” || EM:n
* Since then email sync has been mostly stable — maybe one ticket a month — although the Outlook add-in is still slow to open. || EM:p PF:n
* There’s a dedicated admin support queue and it’s noticeably better than what his end users get. || SP:p
* “When I open a ticket marked ‘urgent’, I expect more than a 48-hour response.” || SP:n
* Sandbox is only on the Enterprise tier — “that’s extortion for a basic feature”. || PB:n
* Per-seat pricing hurts for warehouse staff who log in twice a month. || PB:n
* “Separate stages per pipeline — we have one for new accounts and one for reorders — that’s well done.” || PL:p
* Wants required fields per stage, e.g. a deal can’t move to Quote without a part number. || PL:u
* “Duplicate rules are too strict for us. Two companies called ‘ABC Supply’ in different states get flagged constantly.” || CT:n
* Parent/child account hierarchy works well for their national accounts, though rolled-up revenue in reports ignores the child accounts. || CT:p RP:n
* The deal board with ~3,000 open reorder deals loads in under two seconds — “faster than our ERP, which is a low bar, but still”. || PL:p PF:p
* “Mobile? The warehouse guys don’t use it. A couple of the outside reps do and they seem happy.” || MO:p
* Release notes are clear and he likes the monthly admin webinar. || UX:p
* Suggests a field-usage report showing which custom fields are actually being filled in. || RP:u
* “If I leave this company, whoever replaces me is going to have a bad time. There’s too much tribal knowledge in how this is set up.” || UX:n
* Considering a bigger platform in 2027 — “not because this is bad, because we’re outgrowing it”. || PF:n UX:p
## Interview 14 — Founder, 12-person marketing agency
@ Date: 30 Sep 2026 · Zoom · 30 min · ~40 active deals
- “I picked you because it took me 15 minutes to sign up and have something usable. That’s the whole reason.” || UX:p
- Tracks client pitches and retainers on the board — usually around 40 active deals — and says it’s “exactly as much pipeline as I need”. || PL:p
- “I don’t need 90% of the features. I need a board, contacts, and email. You do those well.” || PL:p CT:p EM:p
- Even with the annual discount it feels pricey for a 12-person agency. || PB:n
- “Why is the cheapest plan with automations $79 a seat? I need, like, two automations.” || PB:n AW:n
- Everyone on the team has full admin rights because setting up roles “looked complicated”. || PM:n UX:n
- Loves the Chrome extension for saving LinkedIn contacts straight into the CRM. || IG:p CT:p
- The extension broke after LinkedIn changed its layout in August and took about two weeks to fix. || IG:n
- “Reporting is overkill for me. I look at one number: pipeline value. It’s right there on the board, great.” || PL:p RP:n
- Emails to clients’ assistants don’t get linked to the deal because the assistant isn’t a contact. || EM:n CT:n
- Wants contacts to be created automatically from people on email threads. || EM:u
- “Proposal tracking — knowing the second a client opens the proposal — is my favourite thing. Feels like a superpower.” || EM:p
- Notifications are far too noisy; she gets pinged every time any client opens any email. || UX:n
- “The board is the best part. Colour-coded by client type, I can see in two seconds which pitches are stalling.” || PL:p
- “Support? Never needed it. That’s a compliment.” || UX:p
- The pipeline view in the mobile app is cramped — “I can see two cards at a time”. || MO:n PL:n
- QuickBooks integration is clunky; invoice sync created duplicate customers in QuickBooks. || IG:n
- “The Asana integration is great. A won deal creates a project automatically. Saves my PM an hour per client.” || IG:p AW:p
- Asked for dark mode — “it’s 2026”. || UX:u
- “Your AI deal summary is… fine? It tells me things I already know.” || PL:u
- Would like a client-facing portal to share deal status. || PL:u
- Can’t remember any downtime. || PF:p
- “I once exported all my data just to see if I could leave. It was easy. Weirdly, that made me trust you more.” || DI:p
- Found the onboarding checklist “a bit patronising, but useful”. || UX:p
- Contact enrichment (company size, industry) is wrong about a third of the time for small businesses. || CT:n
- “I’d pay extra for a decent client-reporting template. Right now I screenshot the dashboard into Google Slides.” || RP:n
- After she removed a user, the billing page kept the old seat count and charged her for 13 seats for two months. || PB:n
- Support refunded the overcharge “without a fight” — she’s still annoyed it happened at all. || SP:p PB:n
- “It’s the first CRM my team didn’t revolt against.” || UX:p
- Would like round-robin meeting booking for the team, Calendly-style. || AW:u
- The iPad app is “basically a blown-up phone app”. || MO:n
- Says she’d renew today — all their client history is in there — “not that I’d pick you again from scratch at this price”. || CT:p PB:n
- “Honestly? Everything is fine. Pipeline’s fine, contacts are fine. Nothing makes me go ‘wow’, nothing makes me angry.” || PL:u CT:u
- The price-increase notice arrived as a PDF attachment in an email that looked exactly like phishing. || PB:n
## Interview 18 — Customer Success Lead, healthcare IT company
@ Date: 7 Oct 2026 · Zoom · 55 min · 260 hospital accounts
* Uses the CRM post-sale for renewals, upsells and health tracking across 260 hospital accounts; says it “replaced three spreadsheets and a Notion page”. || PL:p
* “We bent the deal pipeline into a renewal pipeline. It works, but it feels like wearing someone else’s shoes.” || PL:n
* Wants a native customer health score; today it’s a custom formula field that “breaks if you look at it wrong”. || CT:n
* “The activity timeline per account is good — every email and call in one place before a QBR. Zendesk tickets only show up as titles, though.” || CT:p IG:n
* Asked whether the Zendesk integration could auto-create a renewal-risk task when a P1 ticket opens. || IG:u AW:u
* “HIPAA. We had to fight to get a BAA signed. Legal took 3 months. That’s partly on us, but your team was slow.” || SP:n
* Hiding contract fields from contractors is only possible on Enterprise. || PM:n PB:n
* Renewal forecast is off because multi-year contracts count as one deal with the total contract value. || RP:n PL:n
* “We built our renewal dashboard in an afternoon. My VP said it’s the first time she understood our churn risk at a glance.” || RP:p
* Scheduled email reports are reliable — every Monday at 7am without fail. || RP:p
* Scheduled report PDFs cut off wide tables. || RP:n
* Connecting email sync to their Microsoft 365 tenant needed an IT ticket and admin consent — two weeks end to end. || EM:n
* “Once it’s connected, the sync is invisible. Which is what you want.” || EM:p
* There’s no way to log emails sent from the shared support@ inbox. || EM:n
* Never used the mobile app — “we’re not field people”. || MO:u
* Bulk-editing renewal dates for 60 accounts was easy in the spreadsheet-style list view. || UX:p PL:p
* “Your list view is the most underrated feature you have. I basically live in it.” || UX:p
* Search doesn’t match account aliases — “St. Mary’s” vs “Saint Mary’s” returns different results. || CT:n
* Asked whether a dedicated renewal object, separate from deals, is on the roadmap. || PL:u
* Per-seat price is “reasonable”; the jump to Enterprise is the problem — 2.3x for the three features they need. || PB:n
* Support quality varies: “some agents are brilliant, some clearly haven’t used the product”. || SP:n
* Dashboards with 10+ widgets take around 8 seconds to load. || PF:n RP:n
* “Automations for renewal tasks — 120, 90, 60 days out — run like clockwork.” || AW:p
* Wants automations to assign a task to a team rather than a single owner. || AW:u
* “The pricing calculator on your site said one thing and the quote said another. Not a great start.” || PB:n
* Six years of historical contract data imported fine, except dates in DD/MM format were silently flipped. || DI:n
* Their onboarding specialist was “excellent, patient, and actually knew healthcare”. || SP:p UX:p
* Hopes for an integration with Pendo so product usage shows up on the account. || IG:u
* Calls the new account plans feature “half-baked — nice idea, but there’s no way to share it with the customer”. || CT:n
* Thinks the product has “gotten noticeably better in the last year”. || UX:p
* “I’d give it a 7. Strong reporting, clunky search, and the renewal workaround is getting old.” || RP:p CT:n PL:n
* The Teams integration posts deal updates into channels — “people actually read those”. || IG:p
* “Uptime has been fine. We had one sync outage in July that nobody told us about until we asked.” || PF:p SP:n
"""


def overall_of(aspects):
    s = {a["sentiment"] for a in aspects}
    if "positive" in s and "negative" in s:
        return "mixed"
    if "positive" in s:
        return "positive"
    if "negative" in s:
        return "negative"
    return "neutral"


def parse():
    out = []  # (kind, text, aspects)
    for raw in NOTES.strip().splitlines():
        raw = raw.rstrip()
        if not raw:
            continue
        if raw.startswith("## "):
            out.append(("heading", raw[3:], None))
        elif raw.startswith("# "):
            out.append(("title", raw[2:], None))
        elif raw.startswith("@ "):
            out.append(("context", raw[2:], None))
        elif raw[:2] in ("- ", "* "):
            text, codes = [p.strip() for p in raw[2:].split("||")]
            aspects = []
            for tok in codes.split():
                c, s = tok.split(":")
                aspects.append({"aspect": CODES[c], "sentiment": SENT[s]})
            out.append(("bullet" if raw[0] == "-" else "para", text, aspects))
        else:
            raise ValueError(raw)
    return out


def build():
    rng = random.Random(SEED)
    lines = parse()
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(11)

    items = []
    n = 0
    for kind, text, aspects in lines:
        if kind == "title":
            doc.add_heading(text, level=0)
        elif kind == "heading":
            doc.add_heading(text, level=1)
        elif kind == "context":
            p = doc.add_paragraph()
            r = p.add_run(text)
            r.italic = True
            r.font.color.rgb = RGBColor(0x59, 0x59, 0x59)
        elif kind == "bullet":
            doc.add_paragraph(text, style="List Bullet")
        else:
            # paragraph-style interviews: occasionally a researcher writes a
            # point as a bullet anyway (real notes are inconsistent)
            if rng.random() < 0.12:
                doc.add_paragraph(text, style="List Bullet")
            else:
                doc.add_paragraph(text)
        n += 1
        if aspects is None:
            items.append({"id": f"d{n:04d}", "text": text, "is_feedback": False,
                          "aspects": [], "overall": "neutral"})
        else:
            items.append({"id": f"d{n:04d}", "text": text, "is_feedback": True,
                          "aspects": aspects, "overall": overall_of(aspects)})
    doc.core_properties.title = "Customer Discovery Interviews — CRM Q3/Q4 2026"
    doc.core_properties.author = "Product Research"
    doc.save(HERE / "input.docx")

    labels = {
        "dataset": "interview_docx",
        "domain": "B2B CRM product (pipeline, contacts, email sync, reporting, mobile, integrations, data import, permissions, pricing, support)",
        "format": "customer-research interview notes in a Word document (title, per-interview headings and context lines, one statement per paragraph/bullet)",
        "input_file": "input.docx",
        "taxonomy": [{"aspect": a, "description": d} for a, d in TAXONOMY],
        "items": items,
    }
    (HERE / "labels.json").write_text(json.dumps(labels, ensure_ascii=False, indent=2), encoding="utf-8")
    return labels


def verify(labels):
    doc = Document(HERE / "input.docx")
    paras = [p.text for p in doc.paragraphs if p.text.strip()]
    items = labels["items"]
    assert paras == [i["text"] for i in items], "docx paragraphs != label texts"
    fb = [i for i in items if i["is_feedback"]]
    noise = [i for i in items if not i["is_feedback"]]
    assert len(fb) == TARGET, len(fb)
    tax = {t["aspect"] for t in labels["taxonomy"]}
    assert 8 <= len(tax) <= 14
    for i in fb:
        assert 1 <= len(i["aspects"]) <= 3 and all(a["aspect"] in tax for a in i["aspects"])
        assert len({a["aspect"] for a in i["aspects"]}) == len(i["aspects"])
        wc = len(i["text"].split())
        assert 3 <= wc <= 120, (wc, i["text"])
    assert len({i["text"] for i in fb}) == len(fb), "duplicate texts"
    asp = Counter(a["aspect"] for i in fb for a in i["aspects"])
    shares = {k: v / len(fb) for k, v in asp.items()}
    top = max(shares.values())
    small = [k for k, v in shares.items() if v < 0.04]
    ov = Counter(i["overall"] for i in fb)
    multi = sum(1 for i in fb if len(i["aspects"]) > 1)
    bullets = sum(1 for p in doc.paragraphs if p.style.name == "List Bullet")

    print(f"interview_docx: {len(fb)} feedback items, {len(noise)} noise items "
          f"({len(noise) / len(items):.1%}); {bullets} bullets, {len(fb) - bullets} plain paragraphs")
    print("Aspects (items mentioning):")
    for k, v in asp.most_common():
        sc = Counter(a["sentiment"] for i in fb for a in i["aspects"] if a["aspect"] == k)
        print(f"  {k:26s} {v:3d} ({v / len(fb):5.1%})  +{sc['positive']} -{sc['negative']} ={sc['neutral']}")
    print("Overall:", {k: f"{v} ({v / len(fb):.0%})" for k, v in ov.most_common()})
    print(f"Multi-aspect: {multi} ({multi / len(fb):.0%})")
    lens = sorted(len(i["text"].split()) for i in fb)
    print(f"Word length min/median/max: {lens[0]}/{lens[len(lens) // 2]}/{lens[-1]}")
    assert 0.18 <= top <= 0.30, f"top aspect share {top:.1%} outside 18-30%"
    assert len(small) >= 2, f"need >=2 aspects under 4%, got {small}"
    print("OK: file opens, counts match, text matches, distribution rules hold")


if __name__ == "__main__":
    verify(build())
