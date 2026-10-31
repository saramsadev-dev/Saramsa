"""Deterministic generator for the `email_txt` evaluation dataset.

Domain: "Swyft", a (fictional) ride-hailing service operating in Indian metros.
Format: plain-text dump of customer emails to support, one email per line:
    From: name <email> | Subject: ... | Body: <body text>
with the stray lines real dumps contain between emails ("-----", "Sent from my
iPhone", "Regards, Priya", "> On Mon, ... wrote:") as noise items
(is_feedback = false). Label `text` = the full line for feedback emails.

Run from this folder:  ../../../.venv/Scripts/python.exe build.py
Writes input.txt and labels.json, then verifies and prints a summary.
"""
import json
import random
import re
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

SEED = 7319
random.seed(SEED)
HERE = Path(__file__).resolve().parent
TARGET_FEEDBACK = 200

DRV, PRC, CAN, WAIT, PAY, SUP, APP, SAFE, CLEAN, PROMO = (
    "Driver Behaviour", "Pricing & Surge", "Cancellations", "Pickup Wait Time", "Payments & Refunds",
    "Customer Support", "App & Map Accuracy", "Safety", "Vehicle Cleanliness", "Promotions")
TAXONOMY = [
    (DRV, "driver attitude, professionalism, route choice, driving etiquette, demands for extra cash", 24),
    (PRC, "fares, surge multipliers, upfront estimate vs final charge, extra fees and tolls", 13),
    (CAN, "driver or rider cancellations, being asked to cancel, cancellation fees", 11),
    (WAIT, "ETA accuracy and how long the car takes to reach the pickup", 10),
    (PAY, "charges, double charges, wallet, UPI/card failures, refunds and invoices", 11),
    (SUP, "responsiveness and quality of help from Swyft support", 8),
    (APP, "app bugs and crashes, pickup pin/GPS accuracy, in-app map routing", 9),
    (SAFE, "feeling unsafe, reckless driving, driver/vehicle mismatch, SOS, women's safety", 5),
    (CLEAN, "car condition, cleanliness, smell, broken AC/windows", 2.2),
    (PROMO, "promo codes, discounts, referral credits, offers", 1.5),
]
ASPECTS = [t[0] for t in TAXONOMY]
WEIGHTS = [t[2] for t in TAXONOMY]

FIRST = ["Priya", "Rahul", "Ananya", "Vikram", "Sneha", "Arjun", "Kavitha", "Rohan", "Meera", "Aditya", "Neha",
         "Siddharth", "Pooja", "Karthik", "Divya", "Amit", "Shreya", "Nikhil", "Lakshmi", "Varun", "Ishita",
         "Manoj", "Fatima", "Joseph", "Ayesha", "Harpreet", "Deepak", "Revathi", "Imran", "Tanvi", "Sanjay",
         "Gayatri", "Farhan", "Nandini", "Abhishek", "Sunita", "Rajesh", "Anjali", "Kunal", "Zoya", "Prakash",
         "Elizabeth", "Mohammed", "Swati", "Gaurav", "Bhavna", "Tenzin", "Rekha", "Daniel", "Aparna"]
LAST = ["Sharma", "Iyer", "Nair", "Reddy", "Patel", "Mehta", "Gupta", "Menon", "Rao", "Kulkarni", "Singh",
        "Banerjee", "Das", "Joshi", "Pillai", "Khan", "Fernandes", "Chatterjee", "Agarwal", "Krishnan",
        "Desai", "Bose", "Hegde", "Malhotra", "D'Souza", "Kapoor", "Naidu", "Thomas", "Verma", "Shetty"]
DOMAINS = ["gmail.com", "gmail.com", "gmail.com", "yahoo.co.in", "outlook.com", "hotmail.com", "rediffmail.com",
           "icloud.com", "infosys.com", "thoughtworks.com", "zoho.com", "protonmail.com"]
CITY_AREAS = {
    "Bengaluru": ["Koramangala", "Indiranagar", "HSR Layout", "Whitefield", "Electronic City", "Jayanagar",
                  "Marathahalli", "Malleswaram", "Kempegowda Airport"],
    "Mumbai": ["Andheri East", "Bandra West", "Powai", "Lower Parel", "Thane West", "Mumbai T2"],
    "Delhi NCR": ["Connaught Place", "Cyber City", "Saket", "Noida Sector 62", "Delhi T3"],
    "Hyderabad": ["Hitech City", "Banjara Hills", "Gachibowli"],
    "Pune": ["Viman Nagar", "Hinjewadi", "Kothrud", "Pune station"],
    "Chennai": ["T Nagar", "Velachery", "OMR", "Chennai Central"],
    "Kolkata": ["Salt Lake", "Park Street", "Howrah station"],
}
CITY_W = [30, 22, 18, 10, 8, 7, 5]
DESTS = ["the airport", "the railway station", "my office", "the metro station", "my hotel", "the hospital",
         "the bus stand", "my friend's place", "a client meeting", "my college"]
ROADS = ["ORR", "the Western Express Highway", "the airport road", "NH48", "the Eastern Freeway", "Sohna Road",
         "Hosur Road", "the Mumbai-Pune expressway", "Bellary Road"]
LANDMARKS = ["Phoenix Marketcity", "Inorbit Mall", "Forum Mall", "DLF CyberHub", "Select Citywalk", "Express Avenue"]
CATS = ["Mini", "Sedan", "Prime", "Auto", "XL", "Moto"]
DRIVERS = ["Ramesh", "Suresh", "Manjunath", "Rajesh K", "Imtiaz", "Venkatesh", "Sandeep", "Gurpreet", "Anil",
           "Mahesh", "Salim", "Prakash", "Raju", "Devendra", "Shankar"]
CARS = ["white Dzire", "grey Etios", "white WagonR", "silver Ertiga", "black Innova", "blue Aura", "white Xcent"]
CODES = ["SWYFT50", "RAIN100", "WEEKEND25", "FIRST3", "AIRPORT150", "DIWALI75"]
TIMES = ["6:10 am", "7:45 am", "8:30 am", "9:15 am", "11:40 am", "1:20 pm", "5:50 pm", "6:30 pm", "7:15 pm",
         "9:40 pm", "11:05 pm", "12:30 am", "4:45 am"]


def rs(lo, hi):
    v = random.randint(lo, hi)
    return random.choice([f"Rs {v}", f"Rs. {v}", f"₹{v}", f"INR {v}", f"₹{v}"])


def _date():
    d = date(2026, 9, 1) + timedelta(days=random.randint(0, 58))
    return random.choice([d.strftime("%d %b"), d.strftime("%d/%m"), d.strftime("%A"), d.strftime("%d %B")]).lstrip("0")


SLOTS = {
    "city": lambda: random.choices(list(CITY_AREAS), CITY_W)[0],
    "dest": lambda: random.choice(DESTS), "road": lambda: random.choice(ROADS),
    "landmark": lambda: random.choice(LANDMARKS), "cat": lambda: random.choice(CATS),
    "driver": lambda: random.choice(DRIVERS), "car": lambda: random.choice(CARS),
    "code": lambda: random.choice(CODES), "time": lambda: random.choice(TIMES), "date": _date,
    "fare": lambda: rs(180, 520), "fare2": lambda: rs(560, 1400), "small": lambda: rs(25, 120),
    "cash": lambda: rs(50, 200), "diff": lambda: rs(90, 340), "mins": lambda: str(random.choice([18, 22, 25, 30, 35, 40])),
    "days": lambda: str(random.choice([6, 9, 10, 12, 15, 21])), "km": lambda: str(random.choice([4, 6, 7, 9, 12])),
    "trip": lambda: "CRN" + str(random.randint(10 ** 9, 10 ** 10 - 1)),
    "plate": lambda: f"KA{random.randint(1, 53):02d} {random.choice('ABCDEFMN')}{random.choice('ABCDEFMN')} {random.randint(1000, 9999)}",
}


def fill(t, ctx):
    t = re.sub(r"\{([^{}]*\|[^{}]*)\}", lambda m: random.choice(m.group(1).split("|")), t)

    def slot(m):
        k = m.group(1)
        if k in ("area", "area2") and k not in ctx:
            if "city" not in ctx:
                ctx["city"] = SLOTS["city"]()
            pool = [x for x in CITY_AREAS[ctx["city"]] if x != ctx.get("area")]
            ctx[k] = random.choice(pool)
        if k not in ctx:
            ctx[k] = SLOTS[k]()
        return ctx[k]
    t = re.sub(r"\{(\w+)\}", slot, t)
    return re.sub(r"\ba (Auto|XL)\b", r"an \1", t)


# --------------------------------------------------------------------------
# Content banks (first-person customer voice). Each entry may be a plain string
# (labelled with the bank's aspect/sentiment) or (text, [(aspect, sentiment), ...])
# for sentences that genuinely cover two aspects.
# --------------------------------------------------------------------------
SEG = {}


def bank(aspect, sentiment, items):
    SEG.setdefault((aspect, sentiment), []).extend(items)


bank(DRV, "negative", [
    "The driver, {driver}, was on a phone call the entire ride and missed the turn twice.",
    "My driver refused to switch on the AC and said AC is extra, which I'm pretty sure is not your policy.",
    "The driver called and asked where I was going before coming, then told me it was 'too far' and to book another cab.",
    "He kept taking a longer route even after I showed him Google Maps, and the fare went up by {diff}.",
    "The driver got rude when I asked him to slow down and said 'you want to drive?'.",
    "Driver demanded {cash} in cash on top of the app fare 'for toll', there was no toll on that route at all.",
    "He stopped for CNG with me in the car and the trip timer kept running for {mins} minutes.",
    "He dropped me nearly 1 km before my destination saying he can't enter the lane, it's a normal residential road.",
    "The driver was blasting music and refused to lower it even when I asked politely twice.",
    "He argued with me for 10 minutes about the pickup point instead of just driving 200 metres to my gate.",
    "The driver started the trip before I even got into the car.",
    "Your driver was honking and shouting at other vehicles the whole way, extremely unpleasant ride.",
    "He asked me to give 5 stars and then kept hinting for a tip, very awkward.",
    "Big thanks to your driver for the free sightseeing tour of {area} when I needed to get to {dest}.",
    "The driver spat out of the window twice at a signal and then ate while driving.",
    "He refused to put my suitcase in the boot because there was a CNG cylinder, so I travelled with it on my lap.",
    "The driver kept insisting I pay offline in cash so he could 'close the trip early'.",
    "When I asked him to follow the app route he said the app is useless and he knows better. We got stuck in traffic for 40 minutes.",
    ("The driver picked up another man midway, saying it was his friend, without asking me. I was alone and it was late.", [(DRV, "negative"), (SAFE, "negative")]),
    ("The driver was smoking in the car before picking me up and the whole cab stank of cigarettes.", [(DRV, "negative"), (CLEAN, "negative")]),
])
bank(DRV, "positive", [
    "{driver} was polite, helped with my bags and drove really smoothly.",
    "The driver noticed I'd left my phone on the back seat and called me within 5 minutes to return it. Please pass on my thanks.",
    "My driver waited patiently while I helped my elderly mother into the car and didn't rush us at all.",
    "Very professional driver, knew a shortcut that avoided the jam on {road} and got me there early.",
    "{driver} ({car}) was courteous, kept the AC on without being asked and didn't take a single call while driving.",
    "The driver helped a confused old man at the pickup spot before we left, small thing but it made my day.",
    ("The driver stayed calm when a bike cut him off and drove very carefully the whole way. I felt completely safe.", [(DRV, "positive"), (SAFE, "positive")]),
    "My driver got me to the station with 4 minutes to spare without driving rashly. Absolute legend.",
])
bank(DRV, "neutral", [
    "Is there a way to request the same driver again? {driver} took me to work last week and I'd like to book him regularly.",
    "Can I give feedback on a driver privately without it affecting his rating?",
    "Do your drivers get any training on handling wheelchairs? My father uses one and I want to know before booking.",
])

bank(PRC, "negative", [
    "The app showed {fare} when I booked and I was charged {fare2} at the end with no change in route.",
    "Surge was 2.3x on a weekday night with plenty of cars around. This feels like price gouging.",
    "I was charged a 'convenience fee' of {small} that was never shown before booking.",
    "Airport fares have gone up almost 40% in the last two months for the exact same trip.",
    "The fare for a {km} km trip was {fare2}. An auto would have been a third of that.",
    "There was a waiting charge of {small} even though the driver was the one who arrived late, not me.",
    "Surge in the rain I can understand, but 3x for a {mins} minute ride is just greedy.",
    "Toll charges were added for a route that has no toll.",
    "Congratulations, my {km} km ride cost more than my dinner. Truly premium.",
    "Every single evening from my office it's surge pricing now, I'm paying almost double what I paid in June.",
    "The final bill had a 'route change' charge but the driver took the route the app gave him.",
])
bank(PRC, "positive", [
    "Fares on Mini have been very reasonable lately, cheaper than an auto on some days.",
    "Love that the upfront price stayed the same even though we were stuck in traffic for 30 minutes.",
    "Your new airport flat fare is a great idea, finally a predictable price.",
])
bank(PRC, "neutral", [
    "Could you explain how surge is calculated? The same route is {fare} in the morning and {fare2} at night.",
    "Is there any monthly pass or subscription for daily office commutes?",
    "Why is the Prime fare sometimes cheaper than Mini for the same trip?",
])

bank(CAN, "negative", [
    "Three drivers in a row accepted and then cancelled after making me wait 10+ minutes each.",
    "I was charged a cancellation fee of {small} when the DRIVER cancelled on me.",
    "The driver kept calling and asking me to cancel so he wouldn't get penalised. When I refused he just didn't move.",
    "My ride was cancelled automatically 2 minutes before pickup for an early morning flight and I almost missed check-in.",
    "I cancelled within one minute of booking and was still charged {small}.",
    "My scheduled ride for 5:30 am got cancelled at 5:25 am with no replacement.",
    "At this point booking a Swyft is just a game of how many cancellations I can collect before I give up.",
    "The driver marked me as a no-show and cancelled while I was standing exactly at the pin.",
])
bank(CAN, "positive", [
    "I appreciate that the cancellation fee was waived automatically when the driver was running late.",
])
bank(CAN, "neutral", [
    "What exactly is the cancellation policy? I can't find it anywhere in the app.",
])

bank(WAIT, "negative", [
    "ETA showed 4 minutes and the car took {mins} minutes, the car icon on the map wasn't moving at all.",
    "I waited {mins} minutes at {area} in the heat while the app kept saying the driver was 'arriving'.",
    "Pickup times in {area} have become terrible, anything under 15 minutes is rare now.",
    "The ETA kept jumping from 3 minutes to 12 minutes and back again.",
    "Waited {mins} minutes for a cab at {time}, ended up taking an auto.",
    ("At {time} there were no Minis for 20 minutes, then the app pushed a Prime at nearly double the price.", [(WAIT, "negative"), (PRC, "negative")]),
])
bank(WAIT, "positive", [
    "The car arrived in under 2 minutes, honestly faster than I could get downstairs.",
    "Pickups at {area} have been really quick the last few weeks, never more than 5 minutes.",
])
bank(WAIT, "neutral", [
    "Is there a way to see how many cars are nearby before I book?",
])

bank(PAY, "negative", [
    "I was charged twice for the same trip, {fare} each time, trip ID {trip}.",
    "My refund of {fare} was 'approved' {days} days ago and still hasn't reached my card.",
    "I paid cash to the driver and the app still deducted the fare from my wallet.",
    "UPI payment failed in the app, the money left my account, and now the app says I owe {fare}.",
    "My Swyft wallet balance of {fare} vanished after the app update.",
    "I'm blocked from booking because of an 'outstanding amount' for a trip I never took.",
    "The refund came back as Swyft credits instead of to my card, which I never agreed to.",
    "My card was charged {fare2} for a ride that was cancelled before the driver even arrived.",
])
bank(PAY, "positive", [
    "The refund for the double charge was back on my card in two days, thanks for sorting it so quickly.",
    "Switching payment to UPI mid-trip worked perfectly, nice touch.",
])
bank(PAY, "neutral", [
    "How do I download GST invoices for all my rides last quarter? I need them for office reimbursement.",
    "Can I add my company card as a separate business profile for work rides?",
])

bank(SUP, "negative", [
    "I have raised this through the app three times and keep getting the same automated reply.",
    "Your support chat closed my ticket saying 'issue resolved' when nothing was resolved.",
    "There is no phone number to call, and the in-app chat takes a full day to respond.",
    "The agent said he would escalate it and I've heard nothing for a week.",
    "Your support team asked me for trip details I had already sent twice.",
    "Support offered me a {small} coupon as compensation, which is frankly insulting.",
    "I really enjoy your support bot, it's very consistent: it says sorry and does nothing, every time.",
    "This is my fourth email on the same issue. Please read the thread before replying with a template.",
])
bank(SUP, "positive", [
    "The support agent, Kavya I think, called me back within an hour and sorted everything out.",
    "Your support team actually listened and fixed it the same day. That's rare, so thank you.",
])
bank(SUP, "neutral", [
    "Is there an email address for escalations other than this one?",
])

bank(APP, "negative", [
    "The pickup pin keeps snapping to the main road instead of my building gate, so every driver goes to the wrong place.",
    "The app crashes when I try to add a stop. I'm on the latest version on Android.",
    "The map showed the driver 2 minutes away when he was actually on the other side of the flyover.",
    "The in-app route took us through a road that's been closed for months for metro work.",
    "I can't change my payment method in the app, the screen just keeps loading.",
    "Since the last update I can't see my past trips at all.",
    "Location search doesn't find {landmark}, one of the biggest malls in the city.",
    "The app logged me out and the OTP never arrives, so I can't book at all.",
])
bank(APP, "positive", [
    "The new app update is much smoother, and the pin location is finally accurate at my office.",
])
bank(APP, "neutral", [
    "Can you add an option to save more than two favourite addresses?",
    "Is there a way to share live location with two people instead of just one?",
])

bank(SAFE, "negative", [
    "The driver was overspeeding on {road} at night, easily 110 km/h, and ignored me when I asked him to slow down.",
    "The person driving was not the person in the app photo, and the number plate didn't match either.",
    "I pressed the SOS button and nothing happened, no call, no message.",
    "The driver kept staring at me in the mirror and asking personal questions. I felt very uncomfortable travelling alone at night.",
])
bank(SAFE, "positive", [
    "Share-trip gave my parents peace of mind when I came back late, and someone from your safety team actually called to check in.",
])
bank(SAFE, "neutral", [
    "Do you have an option to request women drivers? A lot of my friends would feel safer.",
])

bank(CLEAN, "negative", [
    "The seats were stained and the car smelled terrible, like wet socks.",
    "The AC wasn't working and the windows wouldn't go down, it was a sauna for 40 minutes.",
    "There were empty bottles and food wrappers all over the back seat.",
])
bank(CLEAN, "positive", [
    "The car was spotless and smelled fresh, rare these days.",
])

bank(PROMO, "negative", [
    "The promo code {code} from your email says 'invalid' every time I apply it.",
    "My referral credits never showed up even though my friend completed his first ride.",
    "The '50% off your first 3 rides' offer only applied to one ride.",
])
bank(PROMO, "positive", [
    "The weekend offer was great, got two airport rides at a big discount.",
])
bank(PROMO, "neutral", [
    "Does the {code} code work on airport rides too?",
])

SUBJECTS = {
    (DRV, "negative"): ["Driver complaint", "Complaint about driver on {date}", "Driver behaviour - trip {trip}",
                        "Very bad experience with your driver", "Unprofessional driver!!", "about my driver",
                        "Complaint against driver {driver}", "Worst ride ever"],
    (DRV, "positive"): ["Great driver", "Compliment for driver {driver}", "Thank you!", "Appreciation for your driver"],
    (DRV, "neutral"): ["Query about drivers", "Request regarding driver", "Question"],
    (PRC, "negative"): ["Overcharged", "Fare complaint", "Pricing", "Unfair charges - {trip}", "Why so expensive??",
                        "Your fares"],
    (PRC, "positive"): ["Good pricing", "Fares"],
    (PRC, "neutral"): ["Question about fares", "Surge pricing query", "Monthly pass?"],
    (CAN, "negative"): ["Cancellation issue", "Cancellations!!", "Ride cancelled", "Complaint - cancellation"],
    (CAN, "positive"): ["Cancellation fee"],
    (CAN, "neutral"): ["Cancellation policy"],
    (WAIT, "negative"): ["Long wait for pickup", "Pickup delay", "ETA", "Waiting time"],
    (WAIT, "positive"): ["Quick pickups"],
    (WAIT, "neutral"): ["Feature question"],
    (PAY, "negative"): ["Payment issue - urgent", "Problem with payment", "Money deducted - {trip}", "Billing problem",
                        "Payment/refund complaint"],
    (PAY, "positive"): ["Thanks", "Payments"],
    (PAY, "neutral"): ["GST invoice request", "Business profile query"],
    (SUP, "negative"): ["No response from support", "Ticket closed without resolution", "Escalation",
                        "Still waiting for a reply"],
    (SUP, "positive"): ["Thanks to your support team"],
    (SUP, "neutral"): ["Escalation contact"],
    (APP, "negative"): ["App not working properly", "Problem with the app", "App issue", "Bug report"],
    (APP, "positive"): ["App update"],
    (APP, "neutral"): ["Feature request", "Suggestion for the app"],
    (SAFE, "negative"): ["SAFETY CONCERN", "Unsafe ride - urgent", "Felt unsafe during my ride"],
    (SAFE, "positive"): ["Thank you - safety team"],
    (SAFE, "neutral"): ["Women drivers option?"],
    (CLEAN, "negative"): ["Car condition", "Car condition was terrible"],
    (CLEAN, "positive"): ["Clean car"],
    (PROMO, "negative"): ["Promo issue", "Offer problem", "Credits/offer complaint"],
    (PROMO, "positive"): ["Weekend offer"],
    (PROMO, "neutral"): ["Promo code query"],
}
GREETINGS = ["Hi,", "Hello team,", "Dear Swyft Support,", "Hi there,", "To whom it may concern,", "Hello,",
             "Dear Sir/Madam,", "Hi Swyft,", "Team,"]
OPENERS = [
    "I booked a {cat} from {area} to {dest} on {date} at {time}.",
    "Trip ID {trip}, {date}.",
    "Writing about my ride this morning from {area}.",
    "Yesterday around {time} I took a ride from {area} to {dest}.",
    "I'm a regular user, almost daily office commute from {area}.",
    "This is about my drop to {dest} on {date}.",
    "I have been using Swyft for about 4 years.",
    "Ride details: {area} to {area2}, {date}, {cat}.",
    "Vehicle {plate} ({car}), {date} evening.",
]
EMO = {
    "negative": ["This is the second time this month.", "Honestly I'm considering deleting the app.",
                 "This is really disappointing.", "I'm very upset about this.", "Not acceptable at all.",
                 "I have screenshots if you need them.", "I expected better from you.",
                 "This keeps happening and nobody seems to care."],
    "positive": ["Just wanted you to know.", "Keep it up.", "Small thing but it matters.", "Really appreciate it."],
    "neutral": ["Thanks in advance.", "Would appreciate a quick reply.", ""],
}
REFUND_ASK = ["Please refund the extra amount.", "I expect a full refund.", "I want my money back."]
ASKS = {
    "negative": ["Please look into this.", "Kindly do the needful.", "I'd appreciate a proper response this time.",
                 "Please call me back on my registered number.", "Please take this seriously.", "Waiting for your reply."],
    "positive": ["", "Please pass this on.", "Thanks!"],
    "neutral": ["", "Thanks.", "Please let me know."],
}
DRV_ASK = ["Please take strict action against this driver.", "This driver should not be on your platform."]
SIGNOFFS = ["Thanks, {first}", "Regards, {first}", "- {first}", "{first} {last}", "Thanks & regards, {first}", "", "",
            "Cheers, {first}"]


def roughen(body):
    r = random.random()
    if r < 0.12:
        body = body.lower()
    elif r < 0.17:
        body = body.replace(".", "!!", 1)
    if random.random() < 0.25:
        words = body.split(" ")
        for k, w in enumerate(words):
            if len(w) > 4 and w.isalpha() and random.random() < 0.05:
                i = random.randint(1, len(w) - 2)
                words[k] = w[:i] + w[i + 1] + w[i] + w[i + 2:]
        body = " ".join(words)
    if random.random() < 0.12:
        body = re.sub(r"\bplease\b", "pls", body)
        body = re.sub(r"\byou\b", "u", body)
    return body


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


def seg(aspect, sent, others, allow_multi):
    for _ in range(30):
        e = CYC.take(("seg", aspect, sent), SEG[(aspect, sent)])
        if isinstance(e, str):
            return e, [(aspect, sent)]
        extra = [a for a, _ in e[1] if a != aspect]
        if allow_multi and not any(a in others for a in extra):
            return e
    return next(x for x in SEG[(aspect, sent)] if isinstance(x, str)), [(aspect, sent)]


def overall_of(labels):
    s = {x[1] for x in labels}
    if "positive" in s and "negative" in s:
        return "mixed"
    if "negative" in s:
        return "negative"
    if "positive" in s:
        return "positive"
    return "neutral"


def pick(k, exclude=()):
    out = []
    while len(out) < k:
        a = random.choices(ASPECTS, WEIGHTS)[0]
        if a not in out and a not in exclude:
            out.append(a)
    return out


def make_plans():
    """Fixed sentiment/shape mix (shuffled); aspects drawn from the long-tail weights."""
    shapes = ([("negative",)] * 117 + [("positive",)] * 22 + [("neutral",)] * 21
              + [("positive", "negative")] * 10 + [("negative", "positive")] * 10
              + [("negative", "negative")] * 12 + [("negative", "neutral")] * 2
              + [("negative", "negative", "negative")] * 6)
    assert len(shapes) == TARGET_FEEDBACK
    random.shuffle(shapes)
    plans = []
    for sh in shapes:
        while True:
            asp = pick(len(sh))
            if all((a, s) in SEG for a, s in zip(asp, sh)):
                break
        plans.append(list(zip(asp, sh)))
    return plans


CONN = {("positive", "negative"): ["But", "However,", "Unfortunately", "That said,"],
        ("negative", "positive"): ["On the bright side,", "To be fair,", "The only good thing:", "That said,"],
        ("negative", "negative"): ["Also,", "On top of that,", "And", "To make it worse,"],
        ("negative", "neutral"): ["Also,", "Separately,", "One more thing:"]}


def lf(s):
    w = s.split(" ", 1)[0]
    if w in ("I", "I'm", "I've", "Swyft", "UPI", "OTP", "SOS", "ETA") or w.startswith("{") or (len(w) > 1 and any(c.isupper() for c in w[1:])):
        return s
    if w.rstrip(",") in DRIVERS or w in ("Share-trip", "Switching"):
        return s
    return s[0].lower() + s[1:]


def compose(labels_plan, first, last):
    ctx = {"first": first, "last": last}
    SLOTS["first"] = lambda: first
    SLOTS["last"] = lambda: last
    segs = []
    labels = []
    for a, s in labels_plan:
        others = [x for x, _ in labels_plan if x != a] + [x for x, _ in labels]
        txt, labs = seg(a, s, others, len(labels_plan) < 3)
        for la in labs:
            if la[0] not in [x[0] for x in labels]:
                labels.append(la)
        segs.append((fill(txt, ctx), s))
    assert len(labels) <= 3
    ov = overall_of(labels)
    lead = labels_plan[0]
    subj_pool = SUBJECTS[(lead[0], lead[1])]
    subject = fill(random.choice(subj_pool), ctx)
    rp = random.random()
    if rp < 0.12:
        subject = "Re: " + subject
    elif rp < 0.16:
        subject = "Fwd: " + subject
    elif rp < 0.24:
        subject = subject.upper() if ov == "negative" else subject
    parts = []
    terse = random.random() < 0.1
    if not terse and random.random() < 0.6:
        parts.append(random.choice(GREETINGS))
    if not terse and random.random() < (0.2 if ov == "neutral" else 0.55):
        parts.append(fill(random.choice(OPENERS), ctx))
    parts.append(segs[0][0])
    for i in range(1, len(segs)):
        c = random.choice(CONN.get((segs[i - 1][1], segs[i][1]), ["Also,"]))
        parts.append(c + " " + lf(segs[i][0]))
    sent_key = "negative" if ov in ("negative", "mixed") else ov
    if terse:
        return subject, roughen(" ".join(parts)), labels, ov
    if random.random() < (0.5 if sent_key == "negative" else 0.35):
        e = random.choice(EMO[sent_key])
        if e:
            parts.append(e)
    if sent_key == "negative" and any(a == DRV and s == "negative" for a, s in labels) and random.random() < 0.35:
        parts.append(random.choice(DRV_ASK))
    elif sent_key == "negative" and any(a in (PRC, PAY, CAN) and s == "negative" for a, s in labels) and random.random() < 0.4:
        parts.append(random.choice(REFUND_ASK))
    elif random.random() < 0.65:
        a = random.choice(ASKS[sent_key])
        if a:
            parts.append(a)
    so = fill(random.choice(SIGNOFFS), ctx)
    if so:
        parts.append(so)
    body = roughen(" ".join(parts))
    return subject, body, labels, ov


def email_addr(first, last):
    f, l = first.lower(), last.lower().replace("'", "")
    style = random.randint(0, 5)
    local = [f"{f}.{l}", f"{f}{l}{random.randint(1, 99)}", f"{f[0]}{l}", f"{f}_{l[:3]}{random.randint(80, 99)}",
             f"{f}{random.randint(1985, 2004)}", f"{l}.{f}"][style]
    return f"{local}@{random.choice(DOMAINS)}"


def build():
    lines, items = [], []
    used = set()
    noise_after = set(random.sample(range(3, TARGET_FEEDBACK - 1), 10))
    noise_kinds = ["-----", "-----", "-----", "-----", "iphone", "iphone", "regards", "regards", "quote", "quote+"]
    random.shuffle(noise_kinds)
    nk = iter(noise_kinds)
    plans = make_plans()
    seen_bodies = set()
    for i in range(TARGET_FEEDBACK):
        while True:
            first, last = random.choice(FIRST), random.choice(LAST)
            if (first, last) not in used:
                used.add((first, last))
                break
        while True:
            subject, body, labels, ov = compose(plans[i], first, last)
            if body.lower() not in seen_bodies:
                seen_bodies.add(body.lower())
                break
        if random.random() < 0.12:
            first_disp = first.upper() if random.random() < 0.3 else first
            name = first_disp
        else:
            name = f"{first} {last}"
        line = f"From: {name} <{email_addr(first, last)}> | Subject: {subject} | Body: {body}"
        lines.append(line)
        items.append({"text": line, "is_feedback": True,
                      "aspects": [{"aspect": a, "sentiment": s} for a, s in labels], "overall": ov})
        if i in noise_after:
            kind = next(nk)
            if kind == "-----":
                extra = ["-----"]
            elif kind == "iphone":
                extra = [random.choice(["Sent from my iPhone", "Sent from my iPhone"])]
            elif kind == "regards":
                extra = [random.choice([f"Regards, {first}", f"Thanks & Regards, {first} {last}"])]
            elif kind == "quote":
                d = date(2026, 9, 1) + timedelta(days=random.randint(0, 50))
                extra = [f"> On {d.strftime('%a')}, {d.day} {d.strftime('%b %Y')} at {random.randint(9, 20)}:{random.randint(10, 59)}, Swyft Support <support@swyft.in> wrote:"]
            else:
                extra = ["> Thank you for reaching out to Swyft. We have escalated your concern to the relevant team and will get back to you within 48 hours."]
            for x in extra:
                lines.append(x)
                items.append({"text": x, "is_feedback": False, "aspects": [], "overall": "neutral"})
    for k, it in enumerate(items, 1):
        it["id"] = f"e{k:04d}"
    items = [{"id": it["id"], "text": it["text"], "is_feedback": it["is_feedback"], "aspects": it["aspects"],
              "overall": it["overall"]} for it in items]
    (HERE / "input.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    labels = {
        "dataset": "email_txt",
        "domain": "ride-hailing service (Indian metros)",
        "format": "plain-text dump of customer support emails, one email per line ('From: ... | Subject: ... | Body: ...') with stray separator/signature/quote lines",
        "input_file": "input.txt",
        "taxonomy": [{"aspect": a, "description": d} for a, d, _ in TAXONOMY],
        "items": items,
    }
    (HERE / "labels.json").write_text(json.dumps(labels, indent=2, ensure_ascii=False), encoding="utf-8")
    return labels


def toks(t):
    return set(re.findall(r"[a-z0-9']+", t.lower()))


def near_dup_fraction(texts, thr=0.8):
    sets = [toks(t) for t in texts]
    flagged = set()
    for i in range(len(sets)):
        for j in range(i + 1, len(sets)):
            a, b = sets[i], sets[j]
            inter = len(a & b)
            if inter / (len(a) + len(b) - inter) >= thr:
                flagged.update((i, j))
    return len(flagged) / len(texts)


def verify(labels):
    with open(HERE / "input.txt", encoding="utf-8") as f:
        file_lines = [ln.rstrip("\n") for ln in f if ln.strip()]
    items = labels["items"]
    assert len(file_lines) == len(items), (len(file_lines), len(items))
    for ln, it in zip(file_lines, items):
        assert ln == it["text"]
    fb = [it for it in items if it["is_feedback"]]
    n = len(fb)
    assert n == TARGET_FEEDBACK, n
    names = {t["aspect"] for t in labels["taxonomy"]}
    for it in fb:
        assert 1 <= len(it["aspects"]) <= 3
        assert all(a["aspect"] in names for a in it["aspects"])
        assert len({a["aspect"] for a in it["aspects"]}) == len(it["aspects"])
        assert it["overall"] == overall_of([(a["aspect"], a["sentiment"]) for a in it["aspects"]])
    asp = Counter(a["aspect"] for it in fb for a in it["aspects"])
    shares = {k: v / n for k, v in asp.items()}
    top = max(shares.values())
    assert 0.18 <= top <= 0.30, top
    assert sum(1 for v in shares.values() if v < 0.04) >= 2, shares
    overall = Counter(it["overall"] for it in fb)
    multi = sum(1 for it in fb if len(it["aspects"]) > 1) / n
    bodies = [it["text"].split("| Body: ", 1)[1] for it in fb]
    wc = [len(it["text"].split()) for it in fb]
    assert min(wc) >= 3 and max(wc) <= 120, (min(wc), max(wc))
    nd = near_dup_fraction(bodies)
    nd7 = near_dup_fraction(bodies, 0.7)
    assert nd <= 0.10, nd
    noise = len(items) - n
    print(f"input.txt lines: {len(file_lines)}  feedback: {n}  noise: {noise} ({noise / len(items):.1%})")
    print("Aspect counts (items mentioning):")
    for k, v in asp.most_common():
        sc = Counter(a["sentiment"] for it in fb for a in it["aspects"] if a["aspect"] == k)
        print(f"  {k:22s} {v:4d} ({v / n:5.1%})  pos={sc['positive']} neg={sc['negative']} neu={sc['neutral']}")
    print("Overall:", {k: f"{v} ({v / n:.1%})" for k, v in overall.most_common()})
    print(f"Multi-aspect: {multi:.1%}   words min/median/max: {min(wc)}/{sorted(wc)[n // 2]}/{max(wc)}   "
          f"near-dup (body) J>=0.8: {nd:.1%}  J>=0.7: {nd7:.1%}")


def acceptable(labels):
    fb = [it for it in labels["items"] if it["is_feedback"]]
    n = len(fb)
    asp = Counter(a["aspect"] for it in fb for a in it["aspects"])
    shares = sorted((v / n for v in asp.values()), reverse=True)
    ov = Counter(it["overall"] for it in fb)
    return (asp.most_common(1)[0][0] == DRV and 0.20 <= shares[0] <= 0.28 and sum(v < 0.04 for v in shares) >= 2
            and 0.08 <= ov["mixed"] / n <= 0.12)


if __name__ == "__main__":
    for attempt in range(100):
        random.seed(SEED + attempt)
        CYC.q.clear()
        labels = build()
        if acceptable(labels):
            break
    print(f"(seed {SEED + attempt})")
    verify(labels)
