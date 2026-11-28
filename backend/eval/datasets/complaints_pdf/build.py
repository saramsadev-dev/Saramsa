"""Build the `complaints_pdf` evaluation dataset.

Telecom (mobile + broadband) operator, monthly complaints report exported as PDF.
Each complaint is drawn as ONE text line:  "C-1234 | 2026-09-14 | Billing | <complaint>"
Page headers / footers / title / intro are noise items (is_feedback=false).

Run:  ../../../.venv/Scripts/python.exe build.py   (from this folder)
"""
import json
import random
import re
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

random.seed(20260914)
HERE = Path(__file__).resolve().parent
TARGET_FEEDBACK = 200

TAXONOMY = [
    ("Billing & Charges", "bill accuracy, unexpected or duplicate charges, refunds, credits, direct debits and fees"),
    ("Network Coverage", "signal strength/availability indoors, outdoors and in transit; dropped calls; SMS delivery"),
    ("Data Speed", "mobile data and broadband throughput, latency, evening slowdowns, throttling"),
    ("Service Outages", "complete loss of service, area-wide faults, status updates and outage compensation"),
    ("Customer Care", "call centre, chat, email and complaint handling: wait times, agent attitude, follow-through"),
    ("Plans & Pricing", "tariff value, price rises, contract terms, data allowances, loyalty and upgrade deals"),
    ("Installation & Technician Visits", "broadband/fibre install appointments, engineer punctuality and workmanship, home moves"),
    ("SIM & Number Porting", "SIM/eSIM delivery and activation, PAC/STAC codes, number transfers, SIM swaps"),
    ("Retail Store Experience", "in-store service, queues, staff advice and sales practices, trade-ins"),
    ("Roaming", "using the service abroad: connectivity, roaming charges and allowances"),
    ("Router & Equipment", "home hub/router performance, wifi range, replacement and return of equipment"),
]
CODES = {
    "BIL": "Billing & Charges", "NET": "Network Coverage", "SPD": "Data Speed", "OUT": "Service Outages",
    "CC": "Customer Care", "PLAN": "Plans & Pricing", "INST": "Installation & Technician Visits",
    "SIM": "SIM & Number Porting", "STORE": "Retail Store Experience", "ROAM": "Roaming", "EQP": "Router & Equipment",
}
SENT = {"-": "negative", "+": "positive", "~": "neutral"}
# Category column as the complaints system records it (often coarse or wrong).
CATEGORY = {
    "BIL": "Billing", "NET": "Network", "SPD": "Broadband/Data", "OUT": "Network Fault", "CC": "Customer Service",
    "PLAN": "Tariffs", "INST": "Installation", "SIM": "SIM/Porting", "STORE": "Retail", "ROAM": "Roaming",
    "EQP": "Equipment",
}
OTHER_CATEGORIES = ["General Enquiry", "Other", "Account", "Customer Service", "Network", "Billing", "Complaints"]

# --------------------------------------------------------------------------------------
# Hand-written complaint bank.  "CODES | text" where CODES = AAA-,BBB+  (- neg, + pos, ~ neutral)
# Mix of customer verbatims and agent-written summaries, as real complaint logs are.
# --------------------------------------------------------------------------------------
BANK = r"""
BIL- | Charged £14.99 twice for the same month. Two identical direct debits on the 1st and 3rd and nobody can explain why.
BIL- | Bill went from 32 to 58 quid with zero explanation. I havent changed anything on my plan
BIL- | Customer disputes £23.40 in premium SMS charges, says she never subscribed to any text service.
BIL-,CC- | Been promised a £40 credit on three separate calls. Still not on my bill. Agents just read a script and hang up.
BIL- | Paid my account in full when I left in July and you are STILL billing me £18.50. Now a debt collector letter. Unreal.
BIL- | Early termination fee of £212 charged even though I was out of contract since March. Want this reversed.
BIL- | why am I paying for handset insurance I cancelled in May??
BIL~ | Cust asking why bill shows a pro-rata charge of £9.12 after mid-cycle plan change. Explained on call, wants it in writing.
BIL-,ROAM- | Got charged roaming in Belfast. Belfast. It's the UK.
PLAN-,STORE- | The annual price rise was never mentioned when I signed up in the shop. Feels like a con tbh.
BIL- | Direct debit taken 6 days early and it bounced my rent. Want the £25 bank fee covered.
BIL- | Itemised bill missing for 3 months, can't see what the £47 of 'other charges' actually is
BIL- | Was told the first month on broadband was free. Billed £35 for it anyway.
BIL-,SIM- | Cust charged for 2 lines after porting one away in Aug. Second line should have closed - billing still active.
BIL- | I'm being charged £6 a month for a 'connectivity add-on' I've never heard of
BIL- | Late payment fee of £7.50 even though the payment went through ON the due date. I have the bank statement.
BIL- | the paper bill fee!! £2.50 a month for paper when I've asked for e-billing about 4 times
BIL~ | Can you send VAT invoices for the business account for Jun-Aug? Customer needs them for her accountant.
BIL- | Billed £89 for data overage. I have an unlimited plan. Explain that.
BIL-,INST- | Charged a £60 call-out fee for a tech visit that never happened (no-show on the 9th). Joke.
BIL- | Customer states account was passed to collections over a £4.10 balance she was never notified about.
BIL- | My dad is 81, he got charged £140 for calls to an 087 number from a scam text. You should be blocking these not billing him
BIL- | Switched to the £20 plan in the app, still getting charged £27. Third month in a row
BIL+,CC+ | Called about a double charge, lady called Priya refunded it in 10 mins while I was on the line. Credit where it's due.
BIL- | £10/month bundle discount for TV dropped off after 6 months, not 24 as I was told
BIL- | apparently I owe 83p. You've sent me 3 letters about it. Printing those letters cost you more than 83p
BIL- | Charged a full month after I cancelled on the 2nd with 30 days notice. Notice should end mid cycle, not roll a full extra month.
BIL~ | Customer wants to move payment date from the 1st to the 15th to line up with payday. Possible on a consumer account?
BIL-,CC- | Online chat agreed to waive the £35 setup fee. It's on the bill. Chat transcript apparently 'not available'. Brilliant.
BIL- | Got a final bill of £312 for a phone I returned within the 14 day cooling off. I have the returns receipt.
BIL~,PLAN~ | Does the April price rise apply to the SIM only deal I took in Feb? Need to know before I decide whether to renew.
BIL-,ROAM- | £45 for 'roaming data' in Spain. My plan includes EU roaming. Second time this year.
BIL- | Cust says she was charged £9.99 for a streaming bolt-on she removed - removal shows in app, charge still applied.
BIL+ | Thank you for sorting the overcharge on my August bill so quickly, refund landed the next day.
BIL-,PLAN- | Contract says £24.00/m, bill says £26.50. 'Mid-contract price adjustment' my foot.
BIL- | Charged for international calls to Poland I never made. Logged as 9 calls at 3am. I was asleep.
BIL~,CC~ | Customer wants a printed breakdown of all charges since April posted to her, does not use the online account.
BIL-,PLAN~ | Bill up £4 again. I'd consider staying if someone offered me a better deal, but nobody ever calls to keep you.
BIL+,PLAN- | Billing is always spot on to be fair, but the price for 30GB is way above what the budget networks charge.
BIL~ | Please add an option to get bill alerts by text instead of email, I never see the emails.
NET- | No signal at all in my house since the mast work in Aug. Have to stand in the garden to send a text. LS6 postcode.
NET- | Calls drop every single time I drive the A38 between Plymouth and Ivybridge. Same spot every time.
NET- | Coverage checker says 'good indoor 4G' for my flat. I get one bar if I hold the phone against the window.
NET- | zero signal on the new estate off Barnfield Rd. whole street has the same problem, neighbours on other networks are fine
NET-,CC- | Reported the coverage issue in Hexham 3 times, every time 'engineers are aware'. Aware for 7 weeks now.
NET- | Customer works from home, constant call drops on Teams over mobile hotspot. Location: Truro town centre.
NET- | Wifi calling is the only way I can make calls at home. Paying for a mobile network I can't use at home.
NET- | Signal drops to SOS only in the Tesco car park in Wrexham. Couldn't even call my wife to say I'd had a bump.
NET~ | Is there any plan to improve coverage around Lochgilphead? Asking before I renew - currently very patchy.
NET- | my phone keeps flipping between 4G and 'E' every few minutes, battery is dying from it
NET- | Coverage is rubbish in rural Powys. Would happily pay a bit more if you actually had a mast near us.
NET- | No signal on the train between Leeds and York at all, tunnel or not. Other people on board are on calls.
NET- | incoming calls go straight to voicemail even with 3 bars. Missed a hospital appointment call because of it
NET-,SPD- | Since moving to Ashford in June: weak signal indoors and when I do get 4G it crawls at 0.5Mbps.
NET- | Customer states 5G icon shows but then drops to No Service within seconds. Area: Salford Quays.
NET- | Texts arriving 2-3 hours late. Got my bank verification code after it had expired. Every time.
NET-,OUT- | Lost signal the whole weekend in Keswick, nothing on the status page, no update. Holiday cottage has no landline.
NET+ | Have to say the signal up in the Highlands on holiday was better than expected, had 4G on most of the NC500.
NET- | Basement office in Manchester, zero bars. Colleagues on other networks get 2-3.
NET-,CC- | Engineer ticket for my coverage problem was closed without anyone contacting me. Problem NOT fixed.
NET- | 5G in my area is a myth
NET~ | Customer asked if a signal booster is available for home use and whether there's a charge for it.
NET- | Calls cut out mid sentence, other person says I sound robotic. Started after some update on your side last month?
NET- | I can hear them, they can't hear me. Every call. New SIM didn't help.
NET- | No coverage at the hospital where I work (Derriford, level 6). Can't be on call because of it.
NET+,BIL- | Signal at home is great now with the new mast, thank you. But I'm still being charged for the booster I sent back.
NET- | Rang 4 times this month about no signal in Bangor. I'm told 'it's a known issue'. Fix it then?
NET- | Customer's elderly mother cannot make emergency calls from her bungalow due to no indoor coverage. Requests urgent review.
NET- | Signal vanishes in my kitchen and bedroom. Literally have a 'phone corner' in the hallway now.
NET- | Cust reports dropped calls at home every evening, approx 6-10pm, LE4. Had 3 network resets, no change.
CC- | On hold 1hr 47min. Then cut off when I was FINALLY transferred to the right team.
CC- | the chatbot is useless. it just keeps sending me links to FAQs that dont answer my question
CC- | Agent was rude and sighed at me repeatedly when I asked him to repeat himself. I'm 74, I'm entitled to ask.
CC- | Asked for a manager callback 3 times. Promised within 48h each time. Zero callbacks.
CC- | Customer complaining that complaint ref 88231 was closed as 'resolved' without her agreement.
CC- | I was told 3 different things by 3 different agents about whether I can cancel. Which is it?
CC- | your phone menu makes me press 1 then 4 then 2 then says 'please visit our website'. thanks for nothing
CC+ | Gavin in the Glasgow call centre was fantastic, patient and actually fixed my problem. Please pass that on.
CC+ | Customer wants to log a compliment for webchat agent Tasha, who sorted his porting mess in one go.
CC- | Called to report a fault and got sold an upgrade instead. Didn't ask for it. Fault still not fixed.
CC-,SIM- | Asked for my PAC code 4 times on the phone, every time they try to 'retain' me instead. Just give me the code.
CC- | Waited 9 days for an email reply to a really simple question.
CC~ | Customer suggests a callback option instead of holding. Says the hold times put her off contacting at all.
CC- | agent hung up on me when I said I wanted to make a complaint
CC- | Spoke to someone who clearly couldnt see my account and just made stuff up. Lost an hour of my life.
CC~ | Customer asking for a postal address to send a formal written complaint to.
CC+,OUT- | Outage on Tuesday was a pain but the guy on the phone was honest about timescales and rang me back as promised.
CC- | Live chat says 'an agent will be with you shortly' for 40 min then just closes the window.
CC- | Being passed back and forth between the broadband team and the mobile team. Neither will own my issue.
CC- | Customer requested deadlock letter to go to the ombudsman. No response in 8 weeks.
CC- | Wrote to the CEO's office in July, got an automated acknowledgement and nothing since.
SPD- | Download speeds of 1.2Mbps on 4G at 8pm. Netflix won't even load. Postcode BS5.
SPD- | Broadband sold as 'up to 500Mb', I'm getting 74 on a wired connection. Sent speed test screenshots twice.
SPD- | Every evening between 7 and 11 the internet becomes unusable. Fine in the morning. Clear congestion.
SPD- | Data so slow I cant load google maps when I'm out. What exactly am I paying for
SPD-,PLAN- | Unlimited data plan but it's throttled after 100GB according to the small print. That is not unlimited.
SPD- | Gaming ping 120-300ms since the start of the month, used to be 15. Fibre line, wired, not wifi.
SPD-,CC- | Speed is 30% of the guaranteed minimum. Was told to restart the router. Did that. Was told to restart the router.
SPD~ | Customer asking if her line can be upgraded to full fibre, current speeds ~35Mb and she works from home.
SPD- | Upload speed is 0.8Mb. Video calls freeze constantly. I'm self employed, this is costing me work.
SPD- | 5G speed today: 2Mbps. My old 3G phone in 2012 was faster
SPD+ | Since the line fault was fixed last week my speeds are back to 900Mb, finally! Thanks to whoever sorted it.
SPD- | Mobile data just stops working randomly for 10-15 min at a time. Signal bars full, nothing loads.
SPD-,BIL~ | Customer requesting partial refund for 3 weeks of slow speeds (avg 12Mb vs 67Mb minimum guarantee).
SPD- | Hotspot speed drops to near nothing after 5 minutes. Plan says tethering is included.
SPD- | Speeds drop to dial-up levels whenever it rains. Openreach cable or your issue, someone needs to own it.
SPD- | Can't stream the football on a Saturday afternoon on 4G anywhere in Cardiff city centre
SPD+,BIL- | Internet speed is honestly brilliant, no complaints there. Billing on the other hand is a mess - charged twice in Sept.
EQP-,SPD- | Wifi is fine but anything wired to the hub caps at 100Mb. Faulty port on the hub?
OUT- | Total broadband outage for 3 days (12-14 Sep). No compensation offered. Status page said 'no known issues' the whole time.
OUT- | Mobile network down across Birmingham Monday morning. Couldn't call in to work. Not even a text to explain.
OUT- | Internet down again. Third time this month. I work from home, I've had to go and sit in a cafe.
OUT-,CC- | Outage 'fixed' according to your text. It isn't. Called to say so, put on hold for 50 mins.
OUT- | Lost landline and broadband for 9 days after roadworks cut the cable. Elderly neighbour relies on her landline for her alarm.
OUT~ | Customer asking whether automatic compensation applies to the outage on 22/09 or if she needs to claim it.
OUT- | No service all day Sunday in Norwich, I run a takeaway and couldnt take phone orders. Want compensation for lost business.
OUT- | the service status page is a joke, it's always green when everything is down
OUT-,BIL- | Paid full price for September but broadband was down for 6 days of it. Expecting a credit.
OUT~ | Is there planned maintenance in CF10 this week? Line keeps dropping overnight.
OUT- | Outage text says 'resolved'. 4 hours later still no data. Restarted the phone 5 times.
OUT+ | Thursday's outage was fixed within 2 hours and you texted updates the whole way. That's how it should be done.
OUT- | Every night around 2am the connection drops for 20 min, router logs show it. Kills my security cameras.
OUT- | Emergency calls were not possible during the outage on the 17th. That is genuinely dangerous.
PLAN- | New customers get 100GB for £15. I've been loyal 9 years and pay £32 for 30GB. The loyalty penalty is real.
PLAN- | Price went up £4.50 in April and now again 'for network investment'. The network is exactly the same.
PLAN~ | Customer would like to know if there's a family plan where data can be shared across 4 lines.
PLAN- | Hit the fair use cap on 'unlimited' broadband and got a warning letter. Nobody told me there was a cap.
PLAN- | Upgrade offer in the app is MORE expensive than what new customers get on the website. Same phone, same data.
PLAN~ | Can I switch from 24 to 12 months at renewal without a fee? Customer considering leaving if not.
STORE-,PLAN- | Store sold me a £60 plan with a tablet I didn't need. Thought it was part of the phone deal. Now stuck for 24 months.
PLAN- | Pricing is so confusing - 3 different prices for the same plan on the website, the app and in store
PLAN~ | Suggestion: let us roll over unused data. I never use more than half of my 50GB.
PLAN+ | The new 12 month SIM only deal is really good value, switched my whole family over to it.
PLAN- | Why does it cost £5 extra to keep a landline I never use? And I'm not allowed to remove it either.
INST- | Engineer didn't turn up for the install on 4 Sep. Took the day off work. No call, nothing.
INST- | Install rescheduled 3 times now. Moved into the house in July, still no broadband at the end of September.
INST- | Technician drilled through my wall in the wrong place and left a cable running across the living room floor.
INST+ | Engineer Marcus was brilliant. On time, tidy, explained everything and tested the wifi in every room. 10/10.
INST- | They said install was 'complete' but the line was never activated. Router light orange for 5 days.
INST-,CC- | Tried to reschedule my installation online, site errored. Called - 70 min hold. Gave up.
INST~ | Customer asking if the engineer needs loft access for the fibre install or just the front room.
INST- | engineer came, said he needed a different team for the pole work, then left. Second team booked for 3 weeks' time.
INST- | Install slot 8am-1pm. Turned up at 5.40pm. I'd already rearranged my whole day around it.
INST- | Engineer dug up the front lawn for the duct and never came back to fill it in. Been 2 weeks.
INST+,SPD+ | Installation was quick and the speeds are exactly as advertised. Happy so far.
INST~ | Customer moving house on 30 Oct, wants to transfer broadband and asks what the lead time is.
SIM- | Ported my number from another network on the 3rd, it's now the 11th and my old number still doesn't work.
SIM- | PAC code didn't work, apparently it had expired. You sent it to me 2 days ago.
SIM- | Replacement SIM ordered 6 Sep never arrived. Been without a working phone for a week.
SIM- | eSIM activation failed 4 times. Tried the QR code on two different phones.
SIM- | Someone did a SIM swap on my account without my permission and got into my bank. How did you let this happen?
SIM~ | Customer asking how long a STAC code takes and whether she keeps her number when she leaves.
SIM- | New SIM says 'SIM not provisioned'. Letter mentions a micro SIM but I got a nano, not sure if that's related.
SIM- | Lost my number during the port. 15 years with that number. Your team says it's 'unrecoverable'. Devastated.
SIM+ | Porting was seamless, had my old number working within 3 hours. Impressed.
SIM-,STORE- | Store gave me a SIM that wasn't activated and the staff said it'd 'start working tonight'. It didn't.
STORE- | Waited 40 min in the Oxford St store with 2 staff chatting at the back while 6 of us queued.
STORE- | Store staff couldnt help with anything account related, told me to call. Then why have a store?
STORE- | Promised in store my trade-in was worth £180. Got £45 once it was 'assessed'.
STORE+ | The team at the Leicester Highcross shop were really helpful setting up my mum's phone. Thank you.
STORE~ | Customer asks whether store appointments can be booked online, the Swindon store is always busy.
STORE-,BIL- | Paid for a case and screen protector in store, then got charged for them again on my phone bill.
ROAM- | Got off the plane in Malaga, no data for 2 days. Roaming on, APN reset, nothing.
ROAM-,PLAN- | Charged £2 a day to roam in France with no warning text. It used to be included.
ROAM~ | Customer travelling to the US in October, asking for roaming rates and if there's a daily pass.
ROAM- | Roaming in Turkey: phone connected but no data whatsoever. 9 day holiday with no maps or messages.
ROAM-,CC- | Couldn't get help while abroad, the 'free from abroad' number kept saying the service was unavailable.
EQP- | Hub keeps rebooting itself 3-4 times a day. Third replacement hub, same thing.
EQP-,PLAN- | Router wifi doesn't reach upstairs. Was told to buy a booster for £8 a month extra. No thanks
EQP-,BIL- | Returned the old router in the prepaid bag as instructed, now being charged £50 for 'non-return'.
EQP~ | Customer asking whether the new hub supports wifi 6 and whether she can use her own mesh system instead.
EQP- | Router admin page won't let me change DNS or open ports. Locked down for no reason.
STORE+,PLAN- | Store staff were lovely but the phone they set up had the wrong plan on it, now paying £10 more than agreed.
NET+,SPD- | Coverage at home is fine, but the data is slow as treacle every evening.
INST+,OUT- | Engineer was polite and quick, but 2 days later the broadband started dropping out every hour.
BIL+,PLAN- | New bill breakdown in the app is much clearer, nice. Shame the price went up again.
CC-,BIL+ | Customer care sorted my bill in the end, but it took 4 calls and over 3 hours to get there.
SIM+,NET- | Porting went fine but I've had no signal at my flat since switching.
PLAN+,NET- | Good value plan, terrible coverage. You get what you pay for I suppose.
SPD+,OUT- | Speeds are fast when it works. Problem is it goes down every couple of days.
SPD+,NET- | The 5G in town is amazing, but go 2 miles out and there's nothing at all.
CC+,BIL- | Agent on the phone was really kind but couldn't remove the late fee, says the system won't let her.
PLAN+,BIL- | Love the unlimited data, hate that my bill is a different amount every single month.
INST+,EQP- | Install went smoothly but nobody said the router has to sit by the master socket, so wifi upstairs is dead.
SPD+,BIL- | New fibre is quick, but the 'free' 3 months turned out to be 3 months half price.
NET-,CC~ | Cust reports no 4G in Penzance since 19/09. Asked to be kept updated by text on progress of the fix.
CC- | Your complaints team close tickets faster than they answer them
CC- | Asked for my call to be recorded for my complaint and the agent said they 'don't do that'. Then why the message?
SPD- | My broadband is slower than my mobile data. Paying £38 a month for that.
BIL- | Customer charged £3.50 per month 'Priority Care' fee, insists she never opted in.
BIL- | The new 'admin fee' for paying by card instead of direct debit is a cheek
PLAN- | Was promised a free upgrade at 18 months by the retention team. Now told that offer 'doesn't exist'.
SIM- | My SIM stopped working overnight. No warning. Apparently it was 'deactivated in error'.
SIM- | Porting my partner's number in has failed twice. Each time we wait 2 days to be told to start again.
CC- | Agent laughed when I said I'd been waiting 3 weeks for a refund. Not funny.
BIL- | Bill shows charges for a second SIM I've never had. Number ending 4471. Not mine.
OUT- | Broadband cuts out for a few seconds every 30 mins or so. Drops my work VPN every single time.
INST- | Engineer left without connecting the line because 'the socket's in the wrong room'. Nobody mentioned that before.
BIL- | You took two payments this month, one for £29 and one for £29.01. Explain please.
PLAN- | The 'student discount' was removed after 3 months without any notice.
"""

NOISE_TITLE = "Northwave Mobile & Broadband - Monthly Customer Complaints Report - September 2026"
NOISE_INTRO = ("This report lists all complaints logged by Customer Experience Operations between "
               "1 and 30 September 2026, in date order. Category reflects the code selected by the logging advisor.")
RUNNING_HEADER = "Monthly Customer Complaints Report - September 2026 (continued)"


def parse_bank():
    out = []
    for line in BANK.strip().splitlines():
        line = line.strip()
        if not line:
            continue
        codes, text = [p.strip() for p in line.split(" | ", 1)]
        aspects = []
        for c in codes.split(","):
            m = re.fullmatch(r"([A-Z]+)([-+~])", c.strip())
            assert m, c
            aspects.append({"aspect": CODES[m.group(1)], "sentiment": SENT[m.group(2)], "_code": m.group(1)})
        sents = {a["sentiment"] for a in aspects}
        if "positive" in sents and "negative" in sents:
            overall = "mixed"
        elif "negative" in sents:
            overall = "negative"
        elif "positive" in sents:
            overall = "positive"
        else:
            overall = "neutral"
        out.append({"text": text, "aspects": aspects, "overall": overall})
    return out


def build():
    complaints = parse_bank()
    assert len(complaints) == TARGET_FEEDBACK, len(complaints)
    texts = [c["text"] for c in complaints]
    assert len(set(texts)) == len(texts), "duplicate complaint text"
    random.shuffle(complaints)

    # dates in September, sorted; ids increasing with small gaps
    days = sorted(random.randint(1, 30) for _ in complaints)
    ref = 1041
    for c, d in zip(complaints, days):
        ref += random.choice([1, 1, 1, 2, 2, 3, 5])
        c["ref"] = f"C-{ref:04d}"
        c["date"] = (date(2026, 9, 1) + timedelta(days=d - 1)).isoformat()
        primary = c["aspects"][0]["_code"]
        r = random.random()
        if r < 0.10:
            cat = random.choice([x for x in OTHER_CATEGORIES if x != CATEGORY[primary]])
        elif r < 0.16 and len(c["aspects"]) > 1:
            cat = CATEGORY[c["aspects"][1]["_code"]]
        else:
            cat = CATEGORY[primary]
        c["category"] = cat
        c["line"] = f"{c['ref']} | {c['date']} | {cat} | {c['text']}"

    # ---------------- PDF layout ----------------
    W, H = landscape(A4)
    margin = 36
    usable = W - 2 * margin
    lh = 11
    page1_rows = 38
    other_rows = 44
    pages = [complaints[:page1_rows]]
    rest = complaints[page1_rows:]
    while rest:
        pages.append(rest[:other_rows])
        rest = rest[other_rows:]
    n_pages = len(pages)

    items = []  # labels in file order

    def noise(text):
        items.append({"text": text, "is_feedback": False, "aspects": [], "overall": "neutral"})

    c = canvas.Canvas(str(HERE / "input.pdf"), pagesize=(W, H))
    c.setTitle("Monthly Customer Complaints Report - September 2026")
    c.setAuthor("Customer Experience Operations")
    for pi, rows in enumerate(pages, start=1):
        y = H - margin
        if pi == 1:
            c.setFont("Helvetica-Bold", 14)
            c.drawString(margin, y - 4, NOISE_TITLE)
            noise(NOISE_TITLE)
            y -= 28
            fs = 9
            while stringWidth(NOISE_INTRO, "Helvetica", fs) > usable:
                fs -= 0.25
            c.setFont("Helvetica", fs)
            c.drawString(margin, y, NOISE_INTRO)
            noise(NOISE_INTRO)
            y -= 22
        else:
            c.setFont("Helvetica-Oblique", 8)
            c.drawString(margin, y, RUNNING_HEADER)
            noise(RUNNING_HEADER)
            y -= 20
        for row in rows:
            fs = 7.5
            while stringWidth(row["line"], "Helvetica", fs) > usable:
                fs -= 0.25
            assert fs >= 6.25, (fs, row["line"])
            c.setFont("Helvetica", fs)
            c.drawString(margin, y, row["line"])
            items.append({"text": row["text"], "is_feedback": True,
                          "aspects": [{"aspect": a["aspect"], "sentiment": a["sentiment"]} for a in row["aspects"]],
                          "overall": row["overall"]})
            y -= lh
        assert y > margin + 10, "page overflow"
        footer = f"Page {pi} of {n_pages}"
        c.setFont("Helvetica", 8)
        c.drawCentredString(W / 2, margin - 14, footer)
        noise(footer)
        c.showPage()
    c.save()

    for i, it in enumerate(items, start=1):
        it["id"] = f"c{i:04d}"
    items = [{"id": it["id"], **{k: v for k, v in it.items() if k != "id"}} for it in items]
    labels = {
        "dataset": "complaints_pdf",
        "domain": "mobile and broadband telecom operator",
        "format": "PDF monthly customer complaints report (one complaint per line: ref | date | category | text)",
        "input_file": "input.pdf",
        "taxonomy": [{"aspect": a, "description": d} for a, d in TAXONOMY],
        "items": items,
    }
    (HERE / "labels.json").write_text(json.dumps(labels, indent=2, ensure_ascii=False), encoding="utf-8")
    return labels


def near_dup_fraction(texts, thr=0.7):
    toks = [set(re.findall(r"[a-z0-9']+", t.lower())) for t in texts]
    flagged = set()
    for i in range(len(toks)):
        for j in range(i + 1, len(toks)):
            a, b = toks[i], toks[j]
            inter = len(a & b)
            if inter and inter / len(a | b) >= thr:
                flagged |= {i, j}
    return len(flagged) / len(texts)


def verify(labels):
    from pypdf import PdfReader

    reader = PdfReader(str(HERE / "input.pdf"))
    lines = []
    for p in reader.pages:
        lines += [ln.strip() for ln in p.extract_text().splitlines() if ln.strip()]
    items = labels["items"]
    assert len(lines) == len(items), (len(lines), len(items))
    for ln, it in zip(lines, items):
        if it["is_feedback"]:
            m = re.fullmatch(r"C-\d{4} \| 2026-09-\d\d \| [^|]+ \| (.*)", ln)
            assert m and m.group(1) == it["text"], (ln, it["text"])
        else:
            assert ln == it["text"], (ln, it["text"])
    fb = [it for it in items if it["is_feedback"]]
    n = len(fb)
    assert n == TARGET_FEEDBACK, n
    names = {t["aspect"] for t in labels["taxonomy"]}
    for it in fb:
        assert 1 <= len(it["aspects"]) <= 3
        assert all(a["aspect"] in names for a in it["aspects"])
        assert len({a["aspect"] for a in it["aspects"]}) == len(it["aspects"])
    asp = Counter(a["aspect"] for it in fb for a in it["aspects"])
    shares = {k: v / n for k, v in asp.items()}
    assert 0.18 <= max(shares.values()) <= 0.30, max(shares.values())
    assert sum(1 for v in shares.values() if v < 0.04) >= 2
    overall = Counter(it["overall"] for it in fb)
    multi = sum(1 for it in fb if len(it["aspects"]) > 1) / n
    wc = [len(it["text"].split()) for it in fb]
    nd = near_dup_fraction([it["text"] for it in fb])
    assert nd <= 0.10, nd
    print(f"input.pdf pages: {len(reader.pages)}  extracted lines: {len(lines)}  feedback: {n}  noise: {len(items) - n}")
    print("Aspect counts (items mentioning):")
    for k, v in asp.most_common():
        sc = Counter(a["sentiment"] for it in fb for a in it["aspects"] if a["aspect"] == k)
        print(f"  {k:34s} {v:4d} ({v / n:5.1%})  pos={sc['positive']} neg={sc['negative']} neu={sc['neutral']}")
    print("Overall:", {k: f"{v} ({v / n:.1%})" for k, v in overall.most_common()})
    print(f"Multi-aspect: {multi:.1%}   words min/median/max: {min(wc)}/{sorted(wc)[n // 2]}/{max(wc)}   near-dup(J>=0.7): {nd:.1%}")


if __name__ == "__main__":
    verify(build())
