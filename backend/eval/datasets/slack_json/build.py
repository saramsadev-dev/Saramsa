"""Deterministic generator for the `slack_json` evaluation dataset.

Domain: "Spendwise", a (fictional) fintech expense-management product (corporate
cards, receipt capture, reimbursements, accounting sync).
Format: Slack channel export (JSON array of message objects) of the internal
#customer-feedback channel, where sales / CS staff paste and paraphrase what
customers told them. Includes channel joins, topic changes, bot reminders and
internal chatter as noise (is_feedback = false).

Run from this folder:  ../../../.venv/Scripts/python.exe build.py
Writes input.json and labels.json, then verifies and prints a summary.
"""
import json
import random
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

SEED = 41017
random.seed(SEED)
HERE = Path(__file__).resolve().parent
TARGET_FEEDBACK = 1000

# --------------------------------------------------------------------------
# Taxonomy
# --------------------------------------------------------------------------
OCR, CARD, INT, REIM, APPR, MOB, REP, REL, SUP, PRICE, POL, ONB, FX, TRV = (
    "Receipt Capture & OCR", "Corporate Cards", "Accounting Integrations", "Reimbursements",
    "Approval Workflows", "Mobile App", "Reporting & Analytics", "Performance & Reliability",
    "Customer Support", "Pricing & Billing", "Policy & Compliance", "Onboarding & Setup",
    "Multi-currency & FX", "Travel Booking")

TAXONOMY = [
    (OCR, "snapping, uploading or emailing receipts; automatic extraction of merchant/date/amount; receipt-to-transaction matching", 22.0),
    (CARD, "physical and virtual card issuance, card controls and limits, declines, card delivery", 13.0),
    (INT, "sync with QuickBooks, NetSuite, Xero, Sage Intacct etc.; GL coding, mapping and exports to the ledger", 11.5),
    (REIM, "repaying out-of-pocket expenses and mileage; payout speed and status", 9.0),
    (APPR, "approval chains, routing rules, delegates, reminders and approval bottlenecks", 9.0),
    (MOB, "iOS/Android app usability, crashes, login, notifications", 8.0),
    (REP, "spend reports, dashboards, budgets, exports", 7.0),
    (REL, "outages, slowness, timeouts, errors and lost work in the web app", 6.0),
    (SUP, "responsiveness and quality of help from support and the CSM", 5.0),
    (PRICE, "plan cost, per-seat pricing, invoices, renewal terms", 4.3),
    (POL, "spend policies, out-of-policy flags, duplicate detection, audit trail, tax compliance", 4.0),
    (ONB, "implementation, HRIS/SSO setup, employee import, training", 4.0),
    (FX, "foreign-currency expenses, exchange rates, international employees", 2.0),
    (TRV, "booking flights and hotels in-app, travel policy at booking", 1.7),
]
ASPECT_NAMES = [t[0] for t in TAXONOMY]
WEIGHTS = [t[2] for t in TAXONOMY]

# --------------------------------------------------------------------------
# Slot fillers
# --------------------------------------------------------------------------
CUSTOMERS = [
    "Acme Logistics", "Brightline Dental Group", "Northwind Traders", "Halcyon Health", "Pinecrest Builders",
    "Kestrel Analytics", "Orbit Freight", "Bluefin Hospitality", "Tandem Robotics", "Meridian Law",
    "Globex", "Initech", "Cobalt Roofing", "Lumen Biotech", "Harborview Schools", "Redwood Staffing",
    "Quarry & Co", "Sparrow Coffee Roasters", "Vantage Media", "Ironclad Security", "Peak Physio",
    "Atlas Field Services", "Juniper Architects", "Saltwater Marine", "Granite State Plumbing",
    "Copperleaf Senior Living", "Nimbus Cloudworks", "Fable & Finch", "Oakridge Veterinary", "Trellis HR",
    "Summit Climbing Gyms", "Bellweather Events", "Crescent Pharmacy", "Driftwood Breweries", "Polaris Solar",
    "Maple Street Bakery", "Evergreen Landscaping", "Hightide Surf Co", "Lattice Software", "Ridgeline Outfitters",
    "Monarch Interiors", "Silverline Transport", "Wildflower Montessori", "Keystone Engineering", "Blue Heron Clinics",
    "Cardinal Insurance Brokers", "Tidewater Construction", "Foxglove Studios", "Uplift Nonprofit Network",
    "Brass Tacks Marketing", "Highland Distillery", "Cedar Valley Farms", "Parallax Games", "Starling Bank Ops",
    "Anchor Point Realty", "Velocity Couriers", "Larkspur Dermatology", "Quantum Leap Tutoring", "Sable Hotels",
    "Morningside Church", "Thistle Telecom", "Pioneer Rail Services", "Seaside Dental", "Rocket Fuel Fitness",
]
CONTACT_NAMES = ["Dana", "Marcus", "Priya", "Tom", "Elena", "Kofi", "Rachel", "Wei", "Brenda", "Luis", "Hannah",
                 "Gordon", "Aisha", "Jordan", "Fatima", "Ben", "Siobhan", "Carlos", "Mei", "Doug", "Ingrid",
                 "Raj", "Kelsey", "Tariq", "Nora", "Pete", "Yuki", "Shanice", "Owen", "Linda"]
ROLES = ["controller", "CFO", "AP lead", "finance ops manager", "VP Finance", "office manager", "head of people ops",
         "staff accountant", "ops director", "founder", "fractional CFO", "payroll manager", "COO", "bookkeeper"]
STAFF = [("U02J7K3L9QZ", "maya.chen"), ("U02M1X8RT4A", "derek.olsen"), ("U03B9PQ6W2E", "sofia.r"),
         ("U03F4ZK1N7C", "jamal.wright"), ("U03K8YH2D5V", "lauren.b"), ("U04A2C6M3XP", "nick.park"),
         ("U04D7V1Q8LS", "ana.morales"), ("U04H3T9B6KF", "chris.donnelly"), ("U04Q5E2R7JW", "tess.k"),
         ("U05A8N4G1ZD", "omar.haddad"), ("U05C1W7P3YB", "becca.liu"), ("U05G6J2S9HM", "will.turner"),
         ("U05L9D5F4QR", "grace.adeyemi"), ("U05R3K8V2NT", "sam.patel"), ("U06B4M1Z7XC", "kat.novak"),
         ("U06E7H5L3PQ", "ryan.oconnor")]
NEW_JOINERS = [("U06K2P8N4RA", "julia.santos"), ("U06M5Q1D9ZB", "ethan.moore"), ("U06P8W3C2VE", "nadia.k"),
               ("U06S1F6J8TL", "marco.bianchi"), ("U06V4G9K1MY", "zoe.fischer"), ("U06X7L2H5QD", "aaron.lee"),
               ("U07A3B8N6WK", "imani.jones"), ("U07C6D1R4SJ", "felix.wagner"), ("U07E9F4T7UP", "leah.cohen"),
               ("U07H2J7V1XN", "diego.ruiz"), ("U07K5M2Y8AR", "hana.sato"), ("U07N8P5Z3BS", "connor.walsh")]
VENDORS = ["Uber", "Delta", "Marriott", "Home Depot", "Starbucks", "Staples", "WeWork", "Lyft", "Hilton",
           "Chipotle", "Shell", "United", "Amazon", "Costco", "Panera", "Hertz", "Best Buy", "DoorDash", "Exxon"]
INTEGRATIONS = ["QuickBooks Online", "NetSuite", "Xero", "Sage Intacct", "QuickBooks", "NetSuite", "Xero"]
DEPTS = ["sales", "field ops", "engineering", "marketing", "warehouse", "clinical", "facilities", "events"]
COUNTRIES = ["Mexico", "Germany", "India", "Brazil", "the Philippines", "Canada", "Poland", "Japan"]
CITIES = ["Lisbon", "Toronto", "London", "Mexico City", "Berlin", "Tokyo", "Dublin", "Barcelona"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]


def _amt():
    v = random.choice([random.uniform(4, 60), random.uniform(60, 400), random.uniform(400, 3200)])
    return f"${v:,.2f}"


SLOTS = {
    "cust": lambda: random.choice(CUSTOMERS),
    "person": lambda: random.choice(CONTACT_NAMES),
    "role": lambda: random.choice(ROLES),
    "vendor": lambda: random.choice(VENDORS),
    "vendor2": lambda: random.choice(VENDORS),
    "amt": _amt,
    "amt2": _amt,
    "bigamt": lambda: f"${random.randint(2, 40) * 500:,}",
    "int": lambda: random.choice(INTEGRATIONS),
    "ver": lambda: f"{random.choice([4, 5])}.{random.randint(0, 19)}.{random.randint(0, 4)}",
    "n": lambda: str(random.choice([3, 4, 5, 6, 7, 8, 9, 11, 12, 14, 17, 23, 30, 41])),
    "big": lambda: str(random.choice([60, 85, 120, 140, 200, 260, 340, 410, 600])),
    "days": lambda: str(random.choice([2, 3, 4, 5, 6, 8, 10, 12])),
    "hours": lambda: str(random.choice([2, 3, 4, 5, 6])),
    "month": lambda: random.choice(MONTHS),
    "weekday": lambda: random.choice(WEEKDAYS),
    "uid": lambda: random.choice(STAFF)[0],
    "uid2": lambda: random.choice(STAFF)[0],
    "tk": lambda: str(random.randint(41000, 69999)),
    "seats": lambda: str(random.choice([18, 25, 40, 55, 80, 120, 150, 230, 340, 500, 900])),
    "dept": lambda: random.choice(DEPTS),
    "country": lambda: random.choice(COUNTRIES),
    "city": lambda: random.choice(CITIES),
    "pct": lambda: str(random.choice([12, 15, 18, 22, 25, 30, 35])),
    "gong": lambda: str(random.randint(10 ** 17, 10 ** 18 - 1)),
    "sfid": lambda: "001" + "".join(random.choice("ABCDEFGHJKLMNPQRSTUVWXYZ0123456789") for _ in range(12)),
    "jira": lambda: str(random.randint(1200, 5800)),
}


def fill(tmpl, ctx):
    tmpl = re.sub(r"\{([^{}]*\|[^{}]*)\}", lambda m: random.choice(m.group(1).split("|")), tmpl)

    def slot(m):
        k = m.group(1)
        if k not in ctx:
            ctx[k] = SLOTS[k]()
        return ctx[k]
    return re.sub(r"\{(\w+)\}", slot, tmpl)


# --------------------------------------------------------------------------
# Content banks: CORES[aspect][sentiment] -> list of fragments (third person,
# as a staff member would paraphrase). IMPACTS[aspect][sentiment] optional.
# --------------------------------------------------------------------------
CORES = defaultdict(lambda: defaultdict(list))
IMPACTS = defaultdict(lambda: defaultdict(list))


def bank(aspect, sentiment, items, impacts=()):
    CORES[aspect][sentiment].extend(items)
    IMPACTS[aspect][sentiment].extend(impacts)


bank(OCR, "negative", [
    "The receipt OCR keeps {reading|grabbing} the tip line as the total on restaurant receipts, so every {vendor} dinner comes in wrong.",
    "OCR misread a {amt} hotel folio as {amt2} and nobody caught it until the audit.",
    "Thermal receipts that are even slightly faded come back with no merchant and no date.",
    "Their field techs snap receipts in the truck and the scanner just spins forever on anything taken at an angle.",
    "Multi-page receipts (hotel folios mostly) only get page one read, the rest is ignored.",
    "Emailing receipts to the receipts@ inbox works maybe 70% of the time, the other 30% just vanish.",
    "The date parser flips day and month on every UK receipt, 03/04 becomes March 4 instead of 3 April.",
    "OCR keeps tagging {vendor} as 'Unknown merchant' even though it's literally printed at the top.",
    "Receipts forwarded from Gmail arrive as an HTML blob and the scanner can't pull anything out of them.",
    "Matching receipts to card transactions is hit or miss, they end up with duplicates: one from the card feed and one from the receipt.",
    "Smart match attached a {vendor} receipt to the wrong {amt} charge from a completely different employee.",
    "Tax lines aren't being extracted at all, so their bookkeeper types VAT in manually on every single one.",
    "PDF invoices from {vendor} upload fine but every field comes back blank.",
    "The OCR is so unreliable they've told employees to just type everything in manually, which kind of defeats the point of us.",
    "Batch upload silently drops receipts, they uploaded {big} and only {n} fewer showed up, no error at all.",
    "Handwritten amounts on taxi receipts are basically a coin flip.",
    "When a receipt has a subtotal and a total, it grabs the subtotal about half the time.",
    "Receipt images get compressed so hard that their auditors can't read them a year later.",
    "Extraction takes 10+ minutes sometimes, people submit before it finishes and the fields stay empty.",
    "Long pharmacy-style receipts get cut off and the total at the bottom never gets read.",
    "Currency detection on receipts is off, a {amt} lunch receipt got read as yen.",
    "Fuel receipts from {vendor} keep landing in Meals after scanning, which their accountant has to fix every week.",
    "Their receipts@ forwarding broke after they moved to Outlook and nothing attaches anymore.",
    "Missing-receipt reminders keep firing even after the receipt has been uploaded and matched.",
    "Uber and Lyft receipts used to auto-attach and stopped about two weeks ago.",
    "The camera auto-capture fires before the receipt is in focus, then the OCR can't read the blurry photo.",
    "On itemized grocery receipts it picks a random line item as the total.",
    "Duplicate detection doesn't catch the same receipt uploaded once by email and once from the phone.",
    "Any receipt in French or German comes back as garbage.",
    "The amount field sometimes picks up the card's last 4 digits. One employee 'spent' $4,821 on a coffee.",
    "Love that the OCR reads the receipt number perfectly and then just guesses the total. Real priorities :clap:",
    "Apparently our 'AI-powered' receipt scanning thinks every Starbucks is a hardware store. Super helpful.",
    "Great news, the OCR has finally hit about 50% accuracy. A coin flip is cheaper though.",
    "Receipts scanned in landscape come out sideways and the fields are all empty.",
    "The merchant name comes through as the payment processor ('SQ *' or 'TST*') instead of the actual restaurant.",
    "Receipts with two totals (one in USD, one in CAD) confuse the scanner every time.",
    "Hotel receipts get read as one lump sum, so room, tax and minibar can't be split out.",
    "They uploaded a {vendor} receipt for {amt} and it was matched to a {amt2} charge from {days} days earlier.",
    "When OCR fails, the expense just says 'Processing' forever instead of letting them type it in.",
], impacts=[
    "Their AP clerk is re-keying basically every receipt now.",
    "Month-end close slipped {days} days because of it.",
    "Approvers have kicked back {n} reports this month for wrong amounts.",
    "Employees have started ignoring the scanner entirely.",
    "Their auditors flagged it, which is a bad look for us.",
    "The {role} is spending Friday afternoons fixing amounts.",
    "They asked if we're actually using AI or a random number generator.",
    "It's the first thing they complain about on every call.",
    "That was literally the feature that won the deal.",
    "Their {dept} team is back to stapling paper receipts to a sheet.",
])
bank(OCR, "positive", [
    "Receipt scanning has been spot on since the last update, they tested {big} receipts and only had to fix {n}.",
    "Their team loves forwarding receipts to the receipts@ address, says it just works.",
    "Auto-matching receipts to card swipes saves their AP person about a day a week.",
    "The Uber/Lyft auto-receipt feature is a big hit with their sales team.",
    "OCR picked up the VAT line on UK receipts correctly, which their old tool never managed.",
    "Batch upload on the web app is way faster now, they dumped a shoebox of {big} receipts in one go and it handled it.",
    "They said the multi-page hotel folio parsing is the best they've seen in any tool.",
    "Field crew who are 'not computer people' are snapping receipts without any training.",
    "Missing-receipt nudges got their receipt compliance from around 60% to over 90%.",
    "Receipt capture working offline and syncing later matters a lot for their remote job sites, and it's been solid.",
    "The {role} said OCR finally reads faded thermal receipts, which was their biggest complaint last year.",
    "Matching email receipts from {vendor} to the card charge is basically instant now.",
    "They ran a side-by-side with their old tool and our scanner got the totals right way more often.",
    "Line-item extraction on hotel bills means they can finally split out the minibar charges automatically.",
    "Emailing a PDF invoice and having it land on the right card transaction 'feels like magic', their words.",
], impacts=[
    "Huge time saver for them.",
    "Their {role} called it 'the one feature I'd fight to keep'.",
    "They're rolling it out to the {dept} team next quarter.",
    "Month-end went {days} days faster.",
])
bank(OCR, "neutral", [
    "Asked whether the OCR can read handwritten receipts or if that's on the roadmap.",
    "They want to know if receipts can be auto-forwarded from a shared Google inbox instead of each person's email.",
    "Question from them: what's the max file size for PDF receipts?",
    "Request: support HEIC images straight from iPhones without converting first.",
    "They asked if extracted line items can be exported, not just the total.",
    "Wondering if we keep the original receipt image or only the compressed one, their auditor is asking.",
    "Asked if we can pull receipts automatically from Amazon Business instead of uploading them.",
    "They want to know how long receipt images are retained after an employee leaves.",
    "Feature request: let employees attach one receipt to several expenses (shared hotel bill).",
    "Asked whether OCR supports Spanish receipts for their Puerto Rico team.",
])

bank(CARD, "negative", [
    "Cards got declined at {vendor} for {n} employees on a trip even though they were well under their limits.",
    "Virtual cards can't be locked to a single merchant, which was the whole reason they bought us.",
    "Physical cards took {days} business days to arrive, new hires had nothing for their first week.",
    "Card controls only allow monthly limits, no per-transaction cap. Their {role} hates that.",
    "When a card gets frozen the employee gets no notification, they just find out at the register.",
    "Replacing a lost card means a brand new number and every subscription on it breaks.",
    "They can't set different limits for weekends vs weekdays, which their fleet team really needs.",
    "Declines show up in the admin view with zero reason code, literally just 'declined'.",
    "Apple Pay provisioning fails for anyone with a hyphen in their last name. Yes, really.",
    "Cards keep getting flagged for fraud on gas station pre-auths.",
    "Their CFO wants to issue cards to contractors and we don't support non-employee cardholders.",
    "Limit increase requests take a full day because they route through us instead of their admin.",
    "Hotel incidental holds tie up {amt} of the card limit for a week after checkout.",
    "International transactions get declined unless they call us beforehand.",
    "They can't bulk-issue cards, someone had to click through {big} employees one at a time.",
    "Spend limits reset at midnight UTC, so West Coast folks get declined on the evening of the last day of the month.",
    "Nothing says 'premium corporate card' like getting declined at a client dinner in front of the client.",
    "A card was charged {amt} twice by the same vendor and the dispute flow is just an email address.",
    "Virtual card numbers can't be copied on mobile, people are retyping 16 digits by hand.",
    "Card shipping only goes to the office address, and half their people are remote.",
    "Cardholders can't see their own remaining limit, so they guess and get declined.",
], impacts=[
    "Their sales team is putting things back on personal cards.",
    "The {role} said it was embarrassing.",
    "They're asking for a call with our card ops team.",
    "That was {n} angry Slack messages to their finance team in one morning.",
    "They're seriously asking whether they should keep their Amex as a backup.",
])
bank(CARD, "positive", [
    "Customer loved the new card controls, merchant category locks were exactly what they needed.",
    "Virtual cards for SaaS subscriptions have been a game changer, they killed {n} zombie subscriptions in the first month.",
    "Instant card issuance from the app got a new hire through his first client trip with zero drama.",
    "They love that they can freeze a card from Slack in about two seconds.",
    "Per-trip cards with an expiry date are their favorite feature.",
    "The metal cards went over really well with their exec team lol.",
    "Real-time swipe notifications have cut their 'what is this charge?' emails massively.",
    "Cashback showed up on the {month} statement and the {role} was pleasantly surprised.",
    "Being able to raise a limit from the admin app in the middle of a trade show saved their week.",
    "Spending limits by department mean the {role} finally stopped approving every purchase by hand.",
    "Card declines dropped to almost nothing after we fixed the MCC rules, they noticed right away.",
], impacts=[
    "They're issuing cards to the {dept} team next.",
    "The {role} says it's the best part of the product.",
])
bank(CARD, "neutral", [
    "Asked if we can issue cards in EUR for their Berlin office.",
    "They want to know if card limits can be set automatically from the employee's department.",
    "Question about whether our cards work for fuel pre-auth at the pump.",
    "Request: let employees ask for a temporary limit bump with a reason field.",
    "They asked about the timeline for Google Pay support.",
    "Asked whether a virtual card can be shared by two people on the same team.",
    "Wondering if we can print their logo on the physical cards.",
    "They want to know how card disputes work and how long they take.",
])

bank(INT, "negative", [
    "{int} sync has been failing silently for {days} days, they only noticed when the books didn't tie out.",
    "Class and location mapping to {int} gets wiped every time someone adds a new GL account.",
    "Exports to {int} create duplicate bills whenever a report is reopened and re-approved.",
    "The {int} connector doesn't support custom segments, so all their department coding is manual.",
    "Sync errors just say 'Something went wrong', no transaction ID, no field name, nothing to go on.",
    "Vendors get created twice in {int}, once as 'Amazon' and once as 'AMAZON MKTPLACE'.",
    "The {int} connection token expires every 30 days and nobody is told until the sync breaks.",
    "Card transactions post to {int} as bills instead of credit card charges, their accountant is losing it.",
    "They can't map our categories to their existing chart of accounts without rebuilding the whole thing.",
    "Subsidiaries in {int} aren't supported, so they're running a separate Spendwise account per entity.",
    "Tax codes don't carry over to {int} at all.",
    "The sync is one-way, so anything they recode in {int} never comes back.",
    "The journal entries we push to {int} use the approval date, not the transaction date, so everything lands in the wrong period.",
    "Receipts don't attach to the {int} transaction, only the line data, so audit means logging into two systems.",
    "Their accountant asked if the {int} sync 'is a feature or a hobby'. Fair question honestly.",
    "Reimbursements export to {int} as one lump sum per batch instead of per employee.",
    "Every time we ship a release the field mapping to {int} resets to defaults.",
    "Deleted expenses stay in {int} after they're removed on our side.",
], impacts=[
    "Close is taking {days} extra days.",
    "Their outside accountant is billing them extra hours for cleanup.",
    "They're seriously considering going back to CSV exports.",
    "This was supposed to be the main reason they switched to us.",
    "Their {role} is reconciling by hand in a spreadsheet again.",
])
bank(INT, "positive", [
    "{int} sync just works now, their {role} said close took {days} days instead of two weeks.",
    "They loved that GL coding rules apply automatically before anything goes to {int}.",
    "The new {int} integration was set up in about 15 minutes, no consultant needed.",
    "Their accountant called out that entries in {int} come through clean with receipts attached.",
    "Two-way sync of categories with {int} saved them a ton of setup time.",
    "Mapping subsidiaries in {int} was painless, which was their big worry going in.",
    "Sync errors now tell them exactly which expense and which field failed, which they really appreciated.",
    "The {role} said our {int} export is the cleanest they've seen from any spend tool.",
], impacts=[
    "They said it pays for the subscription on its own.",
    "Their auditor was happy too.",
])
bank(INT, "neutral", [
    "Asked if we're building a native Sage Intacct connector or if they should stick with the CSV export.",
    "They want to know whether syncing to {int} happens in real time or nightly.",
    "Question: can we push to {int} as journal entries instead of bills?",
    "Request: an option to sync only expenses that are approved and reimbursed.",
    "They're moving from QuickBooks to NetSuite next year and asked how migration works on our side.",
    "Asked if we support Microsoft Dynamics 365 Business Central at all.",
    "They want to know if custom fields can map to {int} dimensions.",
])

bank(REIM, "negative", [
    "Reimbursements are taking {days} business days to hit employees' bank accounts. They were promised next-day.",
    "An employee was owed {amt} and the ACH bounced with no notification to anyone.",
    "Reimbursements only go out in a weekly batch and they can't run an off-cycle payout for urgent cases.",
    "Mileage reimbursement is still using last year's IRS rate.",
    "Employees can't see where their reimbursement is, it just says 'processing' for a week.",
    "Reimbursements can't be routed through payroll, which is how they've always paid people back.",
    "Adding bank details requires the employee to log in on desktop, and half their warehouse staff never do.",
    "Two people got reimbursed twice for the same report and clawing it back has been awkward.",
    "Partial reimbursement isn't possible, it's all or nothing on a report.",
    "Reimbursements over {amt} get held for 'review' with no explanation.",
    "Per diem calculation is off for partial travel days.",
    "One employee joked he'd get his money faster by mailing a check to himself. He's not wrong.",
    "A reimbursement for {amt} went to an old bank account the employee had already removed.",
    "Mileage tracking undercounts trips by a few miles every time, and reps notice.",
], impacts=[
    "Employees are pinging finance daily asking where their money is.",
    "The {role} is getting heat from the CEO about it.",
    "That's {bigamt} sitting on people's personal cards.",
    "Their hourly staff can't really float that kind of money.",
])
bank(REIM, "positive", [
    "Employees are getting reimbursed in 1-2 days now and they've noticed, the {role} got thank-you messages.",
    "Mileage tracking with the automatic GPS log made reimbursements a non-issue for their sales reps.",
    "They loved the instant payout option for urgent reimbursements.",
    "Reimbursement status tracking killed most of their 'where's my money' emails.",
    "Per diem reimbursements calculate automatically and their travelers love not saving every receipt.",
    "Next-day reimbursement was the thing their employees noticed first after the switch.",
])
bank(REIM, "neutral", [
    "Asked if reimbursements can go out twice a week instead of weekly.",
    "They want to know if we support reimbursing via Venmo or PayPal.",
    "Question: can employees choose to be reimbursed through payroll instead of ACH?",
    "Request: configurable mileage rates per state.",
    "Asked whether we can reimburse employees who don't have a US bank account yet.",
])

bank(APPR, "negative", [
    "Approval reminders go out once and then never again, so reports sit for weeks.",
    "When a manager goes on leave there's no way to set a delegate, so everything piles up.",
    "Multi-level approvals don't support 'any one of these three people', it has to be one specific person.",
    "Approvers can't fix a category, only reject the whole report, which annoys everyone.",
    "Approval routing by department breaks whenever someone changes teams in the HRIS.",
    "There's no bulk approve, their {role} clicks through {big} reports at month end.",
    "Rejected reports lose the approver's comment, so employees don't know what to fix.",
    "The approval chain skips the department head for amounts over {amt}, the exact opposite of what they configured.",
    "Approvers get an email per expense instead of per report, their VP got 140 emails in one day.",
    "There's no way to route expenses tagged to a project to the project owner.",
    "The CEO's own expenses route to... the CEO. Their auditors were not amused.",
    "Their VP said approving expenses in Spendwise is 'a great way to practice patience'.",
    "If an approver leaves the company, every report waiting on them is just stuck.",
], impacts=[
    "Average approval time is up to {days} days.",
    "Month end is a fire drill every time.",
    "Managers have started approving without looking just to clear the queue.",
])
bank(APPR, "positive", [
    "Approving from Slack with one click is their managers' favorite feature by far.",
    "Conditional approval rules (only escalate over {amt}) cut their approval time in half.",
    "Delegation worked perfectly while their CFO was out on leave.",
    "Auto-approval for in-policy expenses under {amt} means managers only see the stuff that matters.",
    "The new approval timeline shows exactly who's holding things up, they love it.",
    "Approval reminders finally escalate, reports aren't sitting for weeks anymore.",
])
bank(APPR, "neutral", [
    "Asked whether approvals can route by cost center instead of manager.",
    "Request: a weekly digest of pending approvals for managers.",
    "They want to know if approvers can be forced to leave a comment when rejecting.",
    "Question about whether approval rules can differ by entity.",
    "Asked if finance can approve on behalf of a manager who's out.",
])

bank(MOB, "negative", [
    "The Android app crashes every time someone adds a second receipt to an expense. They're on {ver}.",
    "The iOS app logs people out every couple of days and SSO login on mobile is a nightmare.",
    "Dark mode in the app makes half the buttons invisible.",
    "Push notifications don't arrive on Android at all.",
    "The app takes about 15 seconds to open on older iPhones.",
    "You can't split an expense in the mobile app, only on desktop.",
    "The {ver} update moved the submit button and now nobody can find it.",
    "The app doesn't show the remaining card balance, so people call finance to ask.",
    "The app drains battery with mileage tracking even when it's switched off.",
    "Face ID login stopped working after the latest update.",
    "The tablet layout is just the phone app stretched, it's unusable on their iPads.",
    "The new app redesign is gorgeous, apparently. Nobody can find anything, but gorgeous.",
    "Editing a submitted expense on mobile just shows a blank screen.",
], impacts=[
    "Field staff are just not submitting expenses.",
    "Their IT team has gotten {n} tickets about it.",
    "Reps are saving everything up for Friday on a laptop.",
])
bank(MOB, "positive", [
    "Their field team said the mobile app is the first expense app they don't hate.",
    "The mobile redesign got a lot of love, the {role} said submitting takes seconds now.",
    "They like that they can snap, submit and approve without ever opening a laptop.",
    "The Android home-screen widget for quick capture is a hit with their drivers.",
    "Offline mode in the app saved their crew on a remote job site with no signal.",
    "App store reviews from their own employees were glowing, the {role} forwarded a few.",
])
bank(MOB, "neutral", [
    "Asked if there's an Apple Watch app planned.",
    "They want to know the minimum Android version we support.",
    "Request: let users switch between personal and company profiles in the app.",
    "Question about MDM deployment, can they push the app through Intune?",
])

bank(REP, "negative", [
    "Spend reports can't be filtered by custom field, which is how they track projects.",
    "CSV exports cut off at 10,000 rows with no warning.",
    "The dashboard totals don't match the export, off by {amt} for {month}.",
    "There's no way to schedule a report to email the CFO every month.",
    "The department spend chart lumps anything uncategorized into 'Other' and it's 40% of their spend.",
    "Reports time out if you pick more than three months of data.",
    "They can't see spend by merchant across the whole company, only per card.",
    "There's no budget vs actual view, they assumed there was when they signed.",
    "The report builder is so limited they export everything to Excel and build it there.",
    "Exported dates are in UTC so transactions shift a day for their Pacific team.",
], impacts=[
    "Their board deck took the {role} a whole weekend.",
    "They're paying for a separate BI tool just for basic views.",
])
bank(REP, "positive", [
    "The new spend dashboard is a hit, their CFO checks it every morning.",
    "Budget tracking per department gave them visibility they never had before.",
    "Scheduled reports into Slack were a big win for their exec team.",
    "The custom report builder let them recreate their old Excel pack in an afternoon.",
    "Their {role} pulled the board's spend numbers in ten minutes instead of a day.",
])
bank(REP, "neutral", [
    "Asked if reports can export straight to Google Sheets.",
    "Request: a 'top merchants' widget on the dashboard.",
    "They want to know if dashboards can be shared with board members without a login.",
    "Question about how far back historical data goes in reports.",
    "Asked if we can add a budget field per project.",
])

bank(REL, "negative", [
    "The web app was down for about {hours} hours during their month-end close on {weekday}.",
    "Pages take 8-10 seconds to load for anyone with more than a few hundred expenses.",
    "They lost a draft report with {n} expenses when the app threw a 500 on save.",
    "Our status page said all green while nobody on their team could log in.",
    "Bulk actions spin and then time out about half the time.",
    "Every Monday morning the app crawls, which is exactly when their team submits.",
    "Search is so slow they've stopped using it.",
    "They got logged out mid-approval and lost everything they'd done.",
    "They saw intermittent 'Something went wrong' errors all week.",
    "They asked if our uptime target is 'most days'. Ouch.",
], impacts=[
    "Second outage they've hit this quarter.",
    "Their {role} wants an RCA in writing.",
])
bank(REL, "positive", [
    "They mentioned the app has been noticeably faster since the infra upgrade.",
    "Zero downtime during their year-end close, which they explicitly called out.",
    "Search is instant now, they were happily surprised.",
    "Big exports that used to time out now finish in seconds, the {role} noticed.",
])
bank(REL, "neutral", [
    "Asked if we publish an uptime SLA.",
    "They want to subscribe to status page updates, is there an email option?",
    "Question about whether we have a maintenance window and when it is.",
])

bank(SUP, "negative", [
    "Support took {days} days to reply to a ticket they marked urgent.",
    "Every chat with support starts with 'have you tried clearing your cache?'.",
    "Their CSM has changed three times in six months and nobody reads the account notes.",
    "Support closed their ticket as resolved without fixing anything.",
    "There's no phone support, and they really need it during close.",
    "The support chatbot loops them back to the same help article over and over.",
    "Support answers are clearly copy-paste and don't address the actual question.",
    "They were told an engineer would follow up and never heard back.",
    "Support's response time is impressive if you measure it in geological eras, their words not mine.",
], impacts=[
    "They feel like they're paying for enterprise and getting self-serve.",
])
bank(SUP, "positive", [
    "Shoutout to <@{uid}>, the customer said support fixed their issue in under 10 minutes.",
    "They said their CSM is the best vendor contact they have.",
    "Support stayed on a call with them for an hour to sort out their setup, they were really grateful.",
    "Chat support response times have been great lately and they noticed.",
    "Their {role} said our support team 'actually knows accounting', which is rare.",
])
bank(SUP, "neutral", [
    "Asked if support is available on weekends during month-end.",
    "Question: can they get a Slack Connect channel with support?",
    "They want to know the escalation path for urgent issues.",
])

bank(PRICE, "negative", [
    "They think per-seat pricing is brutal for occasional users who submit one expense a quarter.",
    "The renewal quote came in {pct}% higher than last year with no new features they care about.",
    "Invoices are confusing, they couldn't work out why they were billed for {n} extra seats.",
    "The NetSuite connector being a paid add-on felt like a bait and switch to them.",
    "Their CFO says Ramp offers the same thing for free.",
    "Being charged for inactive users is a real sore point.",
    "They didn't realize SSO was only on the Enterprise tier.",
    "They loved discovering a 'platform fee' on the invoice. Really made their day.",
])
bank(PRICE, "positive", [
    "They said the pricing is fair for what they get, especially compared to Concur.",
    "Moving to usage-based billing made them a lot happier.",
    "The annual discount sealed the deal for them.",
])
bank(PRICE, "neutral", [
    "Asked if there's nonprofit pricing.",
    "They want to know if we can bill quarterly instead of annually.",
    "Question about whether contractors count as paid seats.",
])

bank(POL, "negative", [
    "Out-of-policy flags fire on everything, so approvers just ignore them.",
    "Policies can't tell the difference between client meals and solo meals.",
    "The audit trail doesn't show who changed an expense amount, which their auditors require.",
    "Per diem limits can't be set by city, so NYC and Omaha get the same cap.",
    "Their accountant says our VAT reclaim report isn't HMRC compliant.",
    "The receipt-required threshold is stuck at $75 and they need it at $25.",
])
bank(POL, "positive", [
    "Automatic policy checks caught {n} duplicate expenses in their first month.",
    "Their auditor loved the audit trail export.",
    "Setting different policies per department was way easier than they expected.",
])
bank(POL, "neutral", [
    "Feature ask: let them set an amount below which receipts aren't required.",
    "Asked if we can flag weekend spend automatically.",
    "Question: do we support different policies for contractors vs employees?",
])

bank(ONB, "negative", [
    "Implementation has dragged on for {n} weeks, they were told two.",
    "Employee import from their HRIS failed on {n} records with no error details.",
    "SSO setup with Okta took three calls and still doesn't provision new hires.",
    "The setup checklist is missing steps, nobody told them to verify the bank account first.",
    "Training materials are out of date, the screenshots still show the old UI.",
    "Their admin got locked out halfway through setup and had to wait a day.",
])
bank(ONB, "positive", [
    "They were live in under a week and said onboarding was smooth.",
    "Their implementation manager <@{uid}> got a big shoutout, everything was set up before kickoff.",
    "The Rippling sync pulled in all {big} employees on the first try.",
    "Self-serve onboarding videos meant they didn't need a single training session.",
])
bank(ONB, "neutral", [
    "Asked if we offer a sandbox account for testing before rollout.",
    "They want to know if we can import historical expenses from Expensify.",
    "Question about onboarding contractors who aren't in the HRIS.",
])

bank(FX, "negative", [
    "Foreign-currency expenses get converted at the posting-date rate, not the transaction date, so amounts never match their statements.",
    "Employees in {country} can't submit in local currency, they have to convert to USD themselves.",
    "The FX rate we use is noticeably worse than what their bank shows.",
    "Multi-currency reports only show the USD total, no way to see the original amounts.",
    "Their Toronto team gets a conversion on every expense even though they're paid in CAD.",
])
bank(FX, "positive", [
    "Multi-currency handling was spot on for their team's {city} offsite, everything converted cleanly.",
    "Their London office loves submitting in GBP and having it land correctly in USD for finance.",
])
bank(FX, "neutral", [
    "Asked which FX rate source we use and how often it updates.",
    "Request: let admins override the exchange rate on an expense.",
])

bank(TRV, "negative", [
    "In-app hotel booking showed rates way above what they found on Booking.com.",
    "Flight booking doesn't support multi-city trips.",
    "Travel bookings don't enforce the travel policy at checkout, only after the fact.",
    "They can't book travel on behalf of someone else, which their EAs need.",
])
bank(TRV, "positive", [
    "They used in-app travel booking for their sales kickoff and loved that everything landed in one report.",
    "Booking flights inside the app with the policy built in cut their out-of-policy travel a lot.",
])
bank(TRV, "neutral", [
    "Asked if we're adding rail booking for Europe.",
    "Question about whether loyalty numbers can be saved for in-app bookings.",
])

GENERIC_IMPACT = {
    "negative": [
        "This is the {second|third|fourth} time they've raised it.",
        "They brought it up {twice|three times} on the call.",
        "Renewal is in {month} and this was the first thing on their list.",
        "They're evaluating {Ramp|Brex|Navan|Expensify} right now, so this matters.",
        "Pretty frustrated tbh.", "Their {role} was not happy.", "Not a great look.",
        "They want an update by end of week.", "Escalating since they're one of our bigger accounts.",
        "Honestly a fair complaint.", "They were polite about it but clearly annoyed.",
    ],
    "positive": [
        "Great quote for a case study if marketing wants it.", "Made my week tbh.",
        "They're expanding to the {dept} team partly because of it.", "Their {role} was genuinely excited.",
        "Nice to hear after last quarter.", "They said they'd happily be a reference.",
        "Kudos to whoever built this.",
    ],
    "neutral": [
        "Not urgent, just passing it along.", "Logged it in Productboard.", "Anyone know the answer?",
        "I told them I'd check with product.", "Can someone from product weigh in?",
        "Want to make sure this gets to the right PM.",
    ],
}
CONTEXTS = [
    "Ticket: <https://spendwise.zendesk.com/agent/tickets/{tk}|#{tk}>",
    "Gong: <https://app.gong.io/call?id={gong}|call recording>",
    "They're about {seats} cardholders, renewal in {month}.",
    "Account owner is <@{uid}>.", "cc <@{uid}>", "cc <@{uid}> <@{uid2}>",
    "Screenshots in thread :point_down:", "({seats} seats, mid-market)",
    "SFDC: <https://spendwise.lightning.force.com/lightning/r/Account/{sfid}/view|{cust}>",
]
CLOSERS = {
    "negative": [":fire:", ":sob:", ":face_palm:", ":rotating_light:", ":disappointed:", "ugh", ":upside_down_face:",
                 ":grimacing:", ":skull:"],
    "positive": [":tada:", ":raised_hands:", ":star-struck:", ":muscle:", "nice work team!", ":heart:", ":rocket:",
                 ":clap:"],
    "neutral": [":thinking_face:", ":memo:", "Thoughts?", ":eyes:"],
}
P_COLON = ["{cust}:", "From my call with {cust}:", "{cust} ({role}) on today's QBR:", "Feedback from {cust}:",
           "Paraphrasing {cust}'s {role}:", "Quick one from {cust} -", "Heard from {person} at {cust} -",
           "Notes from the {cust} check-in:", "Renewal call w/ {cust}:", "Via <@{uid}>, {cust}:",
           "Pasting from the {cust} ticket <https://spendwise.zendesk.com/agent/tickets/{tk}|#{tk}>:",
           "On the {cust} demo today:", "{cust} ({seats} cardholders):", "FYI from {cust}:", "{person} @ {cust}:"]
P_COLON_NEG = ["Churn risk :rotating_light: {cust}:", "Escalation from {cust}:", "{cust} again :upside_down_face:",
               "Another one from {cust}:", "Not great news from {cust}:"]
P_COLON_POS = ["Win :tada: {cust}:", "Nice one from {cust}:", "Good news from the {cust} QBR:",
               "Feel-good post :sunflower: {cust}:", "Shoutout from {cust}:"]
P_SAYS = ["Customer at {cust} says", "{cust}'s {role} told me", "{person} from {cust} mentioned", "{cust} is saying",
          "Got an email from {cust}, their {role} says", "Prospect {cust} said during the trial that",
          "Talked to {cust} today and they said", "{person} ({role} at {cust}) says"]
REPLY_PREFIX = ["Same from {cust}:", "+1, {cust} hit this too:", "Adding another, {cust}:",
                "Seeing this at {cust} as well.", "{cust} too :point_up:", "Related, from {cust}:",
                "Not exactly the same but {cust}:"]
CONN = {
    ("negative", "negative"): ["Also,", "On top of that,", "And", "Separately,", "Plus", "Oh and"],
    ("positive", "positive"): ["Also,", "And", "Plus", "On top of that,"],
    ("positive", "negative"): ["But", "That said,", "Downside:", "On the other hand,", "Only complaint:", "However,"],
    ("negative", "positive"): ["On the plus side,", "Good news is", "That said,", "To be fair,", "But"],
    ("negative", "neutral"): ["Also -", "Separately,", "Side note:"],
    ("positive", "neutral"): ["Also -", "Side note:"],
}
NO_SAYS = ("Customer ", "Shoutout", "Asked", "Question", "Request", "Feature ", "They want", "Wondering", "Their implementation")
KEEP_CASE = {"I", "OCR", "Uber", "Apple", "Android", "Our", "Spendwise", "Face", "Ramp", "Booking.com", "NYC", "CSV",
             "SSO", "PDF", "Mileage"}

# --------------------------------------------------------------------------
# Fixed banks: verbatim pastes (first-person customer voice) and very short posts
# --------------------------------------------------------------------------
VERBATIM = [
    ("Honestly we were sold on the receipt scanning and it's been the weakest part. Half our restaurant receipts come in with the tip as the total, and then those wrong numbers sync straight into QuickBooks so now I'm fixing them in two places.", [(OCR, "negative"), (INT, "negative")]),
    ("The card controls are exactly what we wanted. I can give our new office manager a card that only works for office supplies and not worry. And approvals from Slack mean I don't chase anyone anymore.", [(CARD, "positive"), (APPR, "positive")]),
    ("I have employees asking me every day where their money is. We submitted reimbursements on the 3rd and it's the 14th. I opened a ticket and got a reply 4 days later asking for info I'd already given.", [(REIM, "negative"), (SUP, "negative")]),
    ("The new app is great, my team actually uses it. But the website being down on the last day of the month is not acceptable, we had 40 people trying to submit.", [(MOB, "positive"), (REL, "negative")]),
    ("We're planning to switch from QuickBooks to NetSuite in Q1. Before we do, can someone walk us through what happens to our existing mappings and whether we have to redo setup?", [(INT, "neutral"), (ONB, "neutral")]),
    ("Love getting 60 separate emails because someone submitted 60 coffees. Really helps me focus on my actual job.", [(APPR, "negative")]),
    ("We're a 30-person company paying for 30 seats when maybe 8 people ever submit expenses. The renewal quote went up again. I can't justify this to our CEO.", [(PRICE, "negative")]),
    ("The budget view is what I've wanted for years. I showed our CEO department spend vs budget live in our leadership meeting and he asked why we hadn't done this before.", [(REP, "positive")]),
    ("Our auditors asked for a list of every expense edited after approval and who edited it. That report doesn't exist and the audit log doesn't even show amount changes.", [(POL, "negative"), (REP, "negative")]),
    ("Our Mexico City team submits in pesos and the conversion uses a rate from days later. Every expense is a few dollars off the card statement and I reconcile them by hand.", [(FX, "negative")]),
    ("I want to say thank you to Daniela on your support team. She stayed on with me until our issue was fixed and explained exactly what had gone wrong. Best vendor support I've had in years.", [(SUP, "positive")]),
    ("Our travel policy says economy only, but people can book business class through your travel tool and the flag only shows up after it's booked and paid for. That's useless to us.", [(TRV, "negative"), (POL, "negative")]),
    ("Setup was honestly painless. Our implementation person had us connected to Xero and everyone imported from Gusto on the first call.", [(ONB, "positive"), (INT, "positive")]),
    ("Three of my reps had their cards declined at the same hotel in Denver during our sales conference. Limits were fine. Nobody could tell me why. I put six rooms on my personal Amex.", [(CARD, "negative")]),
    ("The camera in the Android app takes the picture before it focuses, then the scanner can't read the blurry photo, so my guys give up and hand me paper receipts at the end of the month.", [(MOB, "negative"), (OCR, "negative")]),
    ("Receipt scanning is better than our old tool by a mile. Wish I could say the same about reimbursements, still 5 business days and sometimes 7.", [(OCR, "positive"), (REIM, "negative")]),
    ("Is it possible to give interns a card that only works Monday to Friday and only at restaurants? Trying to figure out how to handle team lunches.", [(CARD, "neutral")]),
    ("Third time this month the dashboard has just shown a spinner for 10 minutes. I've given up trying in the mornings.", [(REL, "negative")]),
    ("Our close went from 9 days to 4. The NetSuite sync is the reason. I don't say this about software often, but thank you.", [(INT, "positive")]),
    ("Before renewal, can you send over what it would cost if we moved to annual billing and added our Japan entity?", [(PRICE, "neutral")]),
    ("Good to know my reimbursement is 'processing'. It's been processing since before my vacation.", [(REIM, "negative")]),
    ("We like the cards a lot, especially virtual cards for software. The problem is the price, Ramp quoted us basically nothing.", [(CARD, "positive"), (PRICE, "negative")]),
    ("We're 6 weeks into implementation and still not live. Every time we get a new person from your team we have to explain our setup from scratch.", [(ONB, "negative"), (SUP, "negative")]),
    ("My team scans receipts at the restaurant table now instead of stuffing them in their wallets. Accuracy has been surprisingly good.", [(OCR, "positive")]),
    ("My managers can't approve from their phones because the approve button doesn't load on Android. So approvals wait until they're back at a desk, sometimes a week.", [(APPR, "negative"), (MOB, "negative")]),
    ("Our London trip was the smoothest yet. Booked the hotel in the app, paid in pounds, and everything showed up converted correctly in the report.", [(TRV, "positive"), (FX, "positive")]),
    ("I just need to see spend by project. I have a custom field called Project. I cannot filter the report by it. How is that not possible?", [(REP, "negative")]),
    ("Do you have a recommended way to deploy the app to company-managed phones? Our IT team uses Jamf.", [(MOB, "neutral")]),
    ("The duplicate detection caught someone submitting the same $900 hotel bill twice. That alone paid for the year.", [(POL, "positive")]),
    ("Slack approvals are great and our managers love them. Reporting is another story, I'm still exporting everything to Excel to build anything useful.", [(APPR, "positive"), (REP, "negative")]),
    ("We switched to you for the Xero sync and it duplicates every vendor. I have 400 duplicate contacts in Xero now. Please tell me there's a fix coming.", [(INT, "negative")]),
    ("Can your team confirm whether the mobile app keeps working offline? Half our sites have no signal and I need to know before we roll it out to the crews.", [(MOB, "neutral")]),
]
SHORTS = [
    ("{cust}: OCR still broken :face_palm:", [(OCR, "negative")]),
    ("{cust} loves the Slack approvals :tada:", [(APPR, "positive")]),
    ("NetSuite sync down again for {cust} :fire:", [(INT, "negative")]),
    ("{cust} - cards declined at the airport again", [(CARD, "negative")]),
    ("Reimbursements too slow, per {cust}", [(REIM, "negative")]),
    ("{cust} asking if we support Xero", [(INT, "neutral")]),
    ("Android crashing for {cust} on {ver}", [(MOB, "negative")]),
    ("{cust} said onboarding was a breeze :raised_hands:", [(ONB, "positive")]),
    ("virtual cards = big hit at {cust}", [(CARD, "positive")]),
    ("{cust} wants budget reports", [(REP, "neutral")]),
    ("site super slow for {cust} today", [(REL, "negative")]),
    ("{cust}: support was awesome :heart:", [(SUP, "positive")]),
    ("{cust} thinks we're too expensive", [(PRICE, "negative")]),
    ("receipt matching wrong again ({cust})", [(OCR, "negative")]),
    ("approvals stuck again at {cust} :sob:", [(APPR, "negative")]),
    ("{cust} renewing! said the mobile app sold them :tada:", [(MOB, "positive")]),
    ("no delegate approvers = {cust} blocked all week", [(APPR, "negative")]),
    ("Mileage rate wrong per {cust}", [(REIM, "negative")]),
    ("{cust}: exports cap at 10k rows, ugh", [(REP, "negative")]),
    ("{cust} happy w/ new OCR :+1:", [(OCR, "positive")]),
    ("{cust} hates the new app nav", [(MOB, "negative")]),
    ("FX rates off again - {cust}", [(FX, "negative")]),
    ("{cust} - love the audit trail :ok_hand:", [(POL, "positive")]),
    ("QBO duplicates again at {cust}", [(INT, "negative")]),
    ("{cust} wants a sandbox", [(ONB, "neutral")]),
    ("Hotel booking in app overpriced per {cust}", [(TRV, "negative")]),
    ("{cust} CFO: 'cards just work' :muscle:", [(CARD, "positive")]),
    ("{cust} still waiting on support reply, day 5", [(SUP, "negative")]),
    ("{cust} says close was 3 days faster thanks to the sync", [(INT, "positive")]),
    ("scanner can't read faded receipts - {cust}", [(OCR, "negative")]),
]
VERBATIM_WRAP = ['Pasting from {cust}\'s email: "{q}"', "{cust} {role}, verbatim: \"{q}\"",
                 "&gt; {q}\n- {role} at {cust}", "From {person} at {cust} (forwarded): {q}",
                 "Copying what {cust} wrote in the NPS survey: \"{q}\""]

# --------------------------------------------------------------------------
# Noise (is_feedback = false)
# --------------------------------------------------------------------------
BOT_TEXTS = [
    "Reminder: tag feedback with the product area :label:",
    "Reminder: please include the account name and SFDC link when posting feedback.",
    "Weekly digest: 47 feedback posts last week. Top areas: Receipts, Cards, Integrations. <https://spendwise.productboard.com/insights|View in Productboard>",
    "Reminder: Voice of Customer review is Thursday at 2pm PT. Add your top 3 to the doc.",
    "This channel is for customer feedback only. Bugs go to #eng-triage :bug:",
    "Weekly digest: 52 feedback posts last week. Top areas: Receipts, Approvals, Mobile. <https://spendwise.productboard.com/insights|View in Productboard>",
    "Reminder: tag feedback with the product area :label: Untagged posts don't make it into the VoC report.",
    "Weekly digest: 39 feedback posts last week. Top areas: Integrations, Receipts, Reimbursements. <https://spendwise.productboard.com/insights|View in Productboard>",
    "Reminder: if a customer is a churn risk, use :rotating_light: so CS leadership sees it.",
    "Weekly digest: 61 feedback posts last week. Top areas: Receipts, Cards, Reliability. <https://spendwise.productboard.com/insights|View in Productboard>",
]
CHATTER = [
    "thanks <@{uid}>, logged it in Productboard :memo:", "<@{uid}> can you add the SFDC link?",
    "who owns the Xero integration these days?", "on it", "lol",
    "PM for cards here, we're tracking this in <https://spendwise.atlassian.net/browse/CARD-{jira}|CARD-{jira}>, fix targeted for next sprint",
    "Can we keep replies in threads pls :pray:", "Good catch, adding to the VoC deck",
    "Does anyone have a contact at Initech? need to follow up on something",
    "Heads up: the OCR team is shipping a fix for the tip-line issue on Monday",
    "ty!", ":eyes:", "Out tomorrow, <@{uid}> is covering my accounts",
    "Is there a template for posting feedback here?", "moving this to a thread",
    "<@{uid}> is this the same as the one from last week?", "Added to the agenda for Thursday's VoC review",
    "FYI the receipts PM is <@{uid}> now",
]


# --------------------------------------------------------------------------
# Text helpers
# --------------------------------------------------------------------------
MARKUP = re.compile(r"(<[^>]+>|:[a-z0-9_+\-]+:|&gt;|&amp;)")


def lf(s):
    w = s.split(" ", 1)[0]
    if w in KEEP_CASE or w.startswith("{") or w.startswith("<") or (len(w) > 1 and any(c.isupper() for c in w[1:])):
        return s
    return s[0].lower() + s[1:]


def plain_map(text, fn):
    parts = MARKUP.split(text)
    return "".join(p if MARKUP.fullmatch(p) else fn(p) for p in parts)


def escape_amp(text):
    return plain_map(text, lambda p: p.replace("&", "&amp;"))


def typo(p):
    words = p.split(" ")
    out = []
    for w in words:
        if len(w) > 4 and w.isalpha() and random.random() < 0.06:
            i = random.randint(1, len(w) - 2)
            w = w[:i] + w[i + 1] + w[i] + w[i + 2:]
        out.append(w)
    return " ".join(out)


SLANG = [(r"\bwith\b", "w/"), (r"\bbecause\b", "bc"), (r"\bright now\b", "rn"), (r"\byou\b", "u"),
         (r"\bplease\b", "pls"), (r"\bto be honest\b", "tbh")]


def roughen(text):
    r = random.random()
    if r < 0.14:
        text = plain_map(text, str.lower)
    if random.random() < 0.25:
        text = plain_map(text, typo)
    if random.random() < 0.15:
        for pat, rep in SLANG:
            text = plain_map(text, lambda p, pat=pat, rep=rep: re.sub(pat, rep, p))
    if random.random() < 0.2 and text.endswith("."):
        text = text[:-1]
    return text


# --------------------------------------------------------------------------
# Composition
# --------------------------------------------------------------------------
class Cycler:
    def __init__(self):
        self.q = {}

    def take(self, key, items):
        if not self.q.get(key):
            lst = list(items)
            random.shuffle(lst)
            self.q[key] = lst
        return self.q[key].pop()


CYC = Cycler()


def core(aspect, sent):
    return CYC.take(("core", aspect, sent), CORES[aspect][sent])


def impact(aspect, sent):
    own = IMPACTS[aspect][sent]
    if own and random.random() < 0.6:
        return CYC.take(("imp", aspect, sent), own)
    return CYC.take(("gimp", sent), GENERIC_IMPACT[sent])


def pick_aspects(k):
    chosen = []
    while len(chosen) < k:
        a = random.choices(ASPECT_NAMES, WEIGHTS)[0]
        if a not in chosen:
            chosen.append(a)
    return chosen


def prefix_for(sent, first_core, reply):
    if reply:
        return random.choice(REPLY_PREFIX), False
    r = random.random()
    says_ok = sent != "neutral" and not first_core.startswith(NO_SAYS)
    if first_core.startswith("Customer ") or first_core.startswith("Shoutout"):
        return "", False
    if r < 0.30:
        return "", False
    if r < 0.55 and says_ok:
        return random.choice(P_SAYS), True
    pool = P_COLON + (P_COLON_NEG if sent == "negative" else P_COLON_POS if sent == "positive" else [])
    return random.choice(pool), False


def overall_of(labels):
    s = {x[1] for x in labels}
    if "positive" in s and "negative" in s:
        return "mixed"
    if "negative" in s:
        return "negative"
    if "positive" in s:
        return "positive"
    return "neutral"


def compose(labels, reply=False):
    ctx = {}
    cores = [fill(core(a, s), ctx) for a, s in labels]
    lead_sent = labels[0][1]
    pre, says = prefix_for(lead_sent, cores[0], reply)
    pieces = []
    if pre:
        pieces.append(fill(pre, ctx))
    pieces.append(lf(cores[0]) if says else cores[0])
    if len(labels) == 1 and random.random() < {"negative": 0.5, "positive": 0.35, "neutral": 0.25}[lead_sent]:
        pieces.append(fill(impact(*labels[0]), ctx))
        if lead_sent == "negative" and random.random() < 0.3:
            extra = fill(CYC.take(("gimp", "negative"), GENERIC_IMPACT["negative"]), ctx)
            if extra not in pieces:
                pieces.append(extra)
    for i in range(1, len(labels)):
        prev_s, cur_s = labels[i - 1][1], labels[i][1]
        if len(labels) == 2 and i == 1 and random.random() < 0.25:
            pieces.append(fill(impact(*labels[0]), ctx))
        conn = random.choice(CONN.get((prev_s, cur_s), ["Also,"]))
        pieces.append(conn + " " + lf(cores[i]))
    if random.random() < 0.22:
        c = fill(random.choice(CONTEXTS), ctx)
        if random.random() < 0.3:
            pieces.insert(0, c)
        else:
            pieces.append(c)
    if random.random() < 0.4:
        cs = overall_of(labels)
        pool = [":thinking_face:", ":eyes:", ":memo:"] if cs == "mixed" else CLOSERS[cs]
        pieces.append(random.choice(pool))
    text = " ".join(pieces)
    return roughen(escape_amp(text))


def plan_generated(n):
    plans = []
    for _ in range(n):
        r = random.random()
        if r < 0.80:
            s = random.choices(["negative", "positive", "neutral"], [0.575, 0.265, 0.16])[0]
            plans.append([(pick_aspects(1)[0], s)])
        elif r < 0.975:
            a, b = pick_aspects(2)
            m = random.random()
            if m < 0.52:
                sents = random.choice([("positive", "negative"), ("negative", "positive")])
            elif m < 0.84:
                sents = ("negative", "negative")
            elif m < 0.94:
                sents = ("negative", "neutral")
            else:
                sents = ("positive", "positive")
            plans.append([(a, sents[0]), (b, sents[1])])
        else:
            a, b, c = pick_aspects(3)
            if random.random() < 0.5:
                plans.append([(a, "negative"), (b, "negative"), (c, "positive")])
            else:
                plans.append([(a, "negative"), (b, "negative"), (c, "negative")])
    return plans


# --------------------------------------------------------------------------
# Build
# --------------------------------------------------------------------------
def build():
    feedback = []  # (text, labels, reply_parent_index or None)
    n_fixed = len(VERBATIM) + len(SHORTS)
    for plan in plan_generated(TARGET_FEEDBACK - n_fixed):
        feedback.append([plan, None])
    for q, labs in VERBATIM:
        feedback.append([labs, ("verbatim", q)])
    for t, labs in SHORTS:
        feedback.append([labs, ("short", t)])
    random.shuffle(feedback)

    t0 = int(datetime(2026, 6, 1, 15, 0, tzinfo=timezone.utc).timestamp())
    cur = t0
    messages = []  # dicts with "_label"
    by_aspect = defaultdict(list)
    noise_specs = ([("join", j) for j in NEW_JOINERS] + [("topic", None), ("purpose", None)]
                   + [("bot", t) for t in BOT_TEXTS] + [("chat", t) for t in CHATTER])
    random.shuffle(noise_specs)
    noise_slots = set(random.sample(range(1, TARGET_FEEDBACK), len(noise_specs)))
    noise_iter = iter(noise_specs)

    def ts_str(sec):
        return f"{sec}.{random.randint(0, 999999):06d}"

    for idx, (labs, fixed) in enumerate(feedback):
        cur += random.randint(240, 9000) if random.random() < 0.85 else random.randint(30000, 70000)
        if idx in noise_slots:
            kind, payload = next(noise_iter)
            ctx = {}
            m = {"type": "message", "ts": ts_str(cur - random.randint(20, 200))}
            if kind == "join":
                m.update(subtype="channel_join", user=payload[0], user_name=payload[1],
                         text=f"<@{payload[0]}> has joined the channel")
            elif kind == "topic":
                u = STAFF[0]
                m.update(subtype="channel_topic", user=u[0], user_name=u[1],
                         text="set the channel topic: Paste customer feedback here :point_down: One customer per message, tag the product area.")
            elif kind == "purpose":
                u = STAFF[6]
                m.update(subtype="channel_purpose", user=u[0], user_name=u[1],
                         text="set the channel purpose: Raw customer feedback from Sales, CS and Support. Product reads everything here weekly.")
            elif kind == "bot":
                if "digest" in payload:
                    m.update(subtype="bot_message", bot_id="B05VOCDIGST", username="VoC Digest", user_name="VoC Digest", text=payload)
                else:
                    m.update(user="USLACKBOT", user_name="slackbot", text=payload)
            else:
                u = random.choice(STAFF)
                m.update(user=u[0], user_name=u[1], text=fill(payload, ctx))
            m["_label"] = None
            messages.append(m)

        reply_parent = None
        if fixed is None:
            cands = by_aspect[labs[0][0]]
            if cands and random.random() < 0.12:
                reply_parent = random.choice(cands[-15:])
            text = compose(labs, reply=reply_parent is not None)
        elif fixed[0] == "verbatim":
            ctx = {}
            text = escape_amp(fill(random.choice(VERBATIM_WRAP).replace("{q}", fixed[1].replace("{", "{{").replace("}", "}}")), ctx))
            text = text.replace("{{", "{").replace("}}", "}")
        else:
            text = fill(fixed[1], {})
        u = random.choice(STAFF)
        if reply_parent is not None:
            sec = int(float(reply_parent["ts"])) + random.randint(60, 30000)
        else:
            sec = cur
        m = {"type": "message", "ts": ts_str(sec), "user": u[0], "user_name": u[1], "text": text}
        if random.random() < 0.28:
            s = overall_of(labs)
            names = {"negative": ["eyes", "fire", "sob", "+1", "rotating_light", "grimacing"],
                     "positive": ["tada", "raised_hands", "heart", "+1", "clap"],
                     "neutral": ["eyes", "memo", "+1"], "mixed": ["eyes", "+1", "thinking_face"]}[s]
            reacts = []
            for name in random.sample(names, random.randint(1, 2)):
                users = random.sample([x[0] for x in STAFF], random.randint(1, 4))
                reacts.append({"name": name, "users": users, "count": len(users)})
            m["reactions"] = reacts
        if reply_parent is not None:
            m["thread_ts"] = reply_parent["ts"]
            m["parent_user_id"] = reply_parent["user"]
            reply_parent["thread_ts"] = reply_parent["ts"]
            reply_parent["reply_count"] = reply_parent.get("reply_count", 0) + 1
            reply_parent.setdefault("reply_users", [])
            if u[0] not in reply_parent["reply_users"]:
                reply_parent["reply_users"].append(u[0])
        m["_label"] = labs
        messages.append(m)
        if fixed is None and reply_parent is None:
            by_aspect[labs[0][0]].append(m)

    messages.sort(key=lambda m: float(m["ts"]))
    items, out = [], []
    for i, m in enumerate(messages, 1):
        labs = m.pop("_label")
        if "reply_users" in m:
            m["reply_users_count"] = len(m["reply_users"])
        out.append(m)
        if labs is None:
            items.append({"id": f"s{i:04d}", "text": m["text"], "is_feedback": False, "aspects": [], "overall": "neutral"})
        else:
            asp = [{"aspect": a, "sentiment": s} for a, s in labs]
            ov = overall_of(labs)
            items.append({"id": f"s{i:04d}", "text": m["text"], "is_feedback": True, "aspects": asp, "overall": ov})

    (HERE / "input.json").write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    labels = {
        "dataset": "slack_json",
        "domain": "fintech expense-management product (corporate cards, receipts, reimbursements, accounting sync)",
        "format": "Slack channel export JSON (#customer-feedback) - array of message objects; feedback is the `text` field",
        "input_file": "input.json",
        "taxonomy": [{"aspect": a, "description": d} for a, d, _ in TAXONOMY],
        "items": items,
    }
    (HERE / "labels.json").write_text(json.dumps(labels, indent=2, ensure_ascii=False), encoding="utf-8")
    return labels


# --------------------------------------------------------------------------
# Verification
# --------------------------------------------------------------------------
def toks(t):
    t = MARKUP.sub(" ", t.lower())
    return set(re.findall(r"[a-z0-9']+", t))


def near_dup_fraction(texts, thr=0.8):
    sets = [toks(t) for t in texts]
    flagged = set()
    for i in range(len(sets)):
        a = sets[i]
        for j in range(i + 1, len(sets)):
            b = sets[j]
            if not a or not b:
                continue
            inter = len(a & b)
            if inter / (len(a) + len(b) - inter) >= thr:
                flagged.add(i)
                flagged.add(j)
    return len(flagged) / len(texts)


def verify(labels):
    data = json.loads((HERE / "input.json").read_text(encoding="utf-8"))
    items = labels["items"]
    assert len(data) == len(items)
    for m, it in zip(data, items):
        assert m["text"] == it["text"]
    fb = [it for it in items if it["is_feedback"]]
    n = len(fb)
    assert n == TARGET_FEEDBACK, n
    names = {t["aspect"] for t in labels["taxonomy"]}
    assert 8 <= len(names) <= 14
    for it in fb:
        assert 1 <= len(it["aspects"]) <= 3, it
        assert all(a["aspect"] in names for a in it["aspects"])
        assert len({a["aspect"] for a in it["aspects"]}) == len(it["aspects"])
        assert it["overall"] in ("positive", "negative", "neutral", "mixed")
    asp = Counter(a["aspect"] for it in fb for a in it["aspects"])
    shares = {k: v / n for k, v in asp.items()}
    top = max(shares.values())
    assert 0.18 <= top <= 0.30, top
    assert sum(1 for v in shares.values() if v < 0.04) >= 2, shares
    overall = Counter(it["overall"] for it in fb)
    multi = sum(1 for it in fb if len(it["aspects"]) > 1) / n
    wc = [len(it["text"].split()) for it in fb]
    assert min(wc) >= 3 and max(wc) <= 120, (min(wc), max(wc))
    nd = near_dup_fraction([it["text"] for it in fb])
    nd7 = near_dup_fraction([it["text"] for it in fb], 0.7)
    assert nd <= 0.10, nd
    noise = len(items) - n
    print(f"input.json messages: {len(data)}  feedback: {n}  noise: {noise} ({noise / len(items):.1%})")
    print("Aspect counts (items mentioning):")
    for k, v in asp.most_common():
        sc = Counter(a["sentiment"] for it in fb for a in it["aspects"] if a["aspect"] == k)
        print(f"  {k:28s} {v:4d} ({v / n:5.1%})  pos={sc['positive']} neg={sc['negative']} neu={sc['neutral']}")
    print("Overall:", {k: f"{v} ({v / n:.1%})" for k, v in overall.most_common()})
    print(f"Multi-aspect: {multi:.1%}  replies: {sum(1 for m in data if 'parent_user_id' in m)}  "
          f"words min/median/max: {min(wc)}/{sorted(wc)[n // 2]}/{max(wc)}  near-dup J>=0.8: {nd:.1%}  J>=0.7: {nd7:.1%}")


if __name__ == "__main__":
    verify(build())
