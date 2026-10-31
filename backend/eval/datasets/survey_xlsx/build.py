"""Build the `survey_xlsx` evaluation dataset.

Online learning platform, survey-tool XLSX export (sheet "Responses").
Each row carries exactly ONE open-text answer, either under
"What did you like most?" or "What should we improve?"; the other cell is
blank or "-".  Writes input.xlsx and labels.json next to this script.

Run:  ../../../.venv/Scripts/python.exe build.py
"""
from __future__ import annotations

import json
import random
import string
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

SEED = 20261031
HERE = Path(__file__).resolve().parent
TARGET = 200

TAXONOMY = [
    ("Course Content", "quality, depth, relevance, structure and freshness of course material"),
    ("Instructors", "teaching style, expertise and responsiveness of instructors"),
    ("Video Player", "playback, speed controls, buffering, quality settings, in-player notes"),
    ("Mobile App", "iOS/Android/iPad app stability, speed, features and UI"),
    ("Quizzes & Assignments", "quizzes, exercises, labs, projects, exams and grading"),
    ("Certificates", "completion certificates: issuance, design, verification, recognition"),
    ("Pricing & Subscription", "price level, plans, discounts, renewals, cancellation, refunds"),
    ("Community & Forums", "discussion forums, Q&A threads, study groups, peer interaction"),
    ("Search & Discovery", "finding courses: search, filters, recommendations, navigation/UI"),
    ("Progress Tracking", "progress bars, completion status, streaks, sync, resume, reminders"),
    ("Downloads & Offline", "downloading videos/resources and offline viewing"),
    ("Customer Support", "help desk, chat, email support responsiveness and quality"),
    ("Accessibility & Captions", "captions, subtitles, transcripts, screen-reader support"),
]

CODES = {
    "CC": "Course Content", "IN": "Instructors", "VP": "Video Player", "MA": "Mobile App",
    "QZ": "Quizzes & Assignments", "CE": "Certificates", "PR": "Pricing & Subscription",
    "CM": "Community & Forums", "SN": "Search & Discovery", "PT": "Progress Tracking",
    "DL": "Downloads & Offline", "CS": "Customer Support", "AX": "Accessibility & Captions",
}
SENT = {"p": "positive", "n": "negative", "u": "neutral"}

# ---------------------------------------------------------------------------
# Hand-written content bank.  Format per line:
#   text || CODE:s CODE:s [|| L|I]
# L/I forces the column (liked / improve); otherwise positive -> liked,
# everything else -> improve.
# ---------------------------------------------------------------------------
BANK = r"""
The Python for Data Analysis track. Actually finished it, which is a first for me with online courses. || CC:p
instructors who clearly work in the field, not just read slides || IN:p
Dr. Okafor's statistics course is honestly better than the one I paid $1,400 for at uni || IN:p CC:p
Being able to speed up to 1.75x without the voice going chipmunk || VP:p
the app!! I do lessons on the train every morning, 25 min each way, perfect fit || MA:p
Short videos. 6-8 mins is the sweet spot for my attention span lol || CC:p
Quizzes after every module actually make me remember stuff instead of just binge watching || QZ:p
Got my AWS cert prep done in 3 weeks and passed the actual exam first try 🎉 || CC:p
Certificate shows up on LinkedIn with a verification link, my manager actually checked it || CE:p
Price. $14/month for everything is a steal compared to what bootcamps charge || PR:p
community forum people answer fast, someone helped me debug my SQL join at like 1am || CM:p
The way the course is structured, theory first then a hands-on project. Makes it stick. || CC:p
Downloading videos for my flights. Did a whole module between Dubai and Manila with no wifi || DL:p
The progress bar and streaks, I'm a sucker for streaks. 41 days and counting || PT:p
Clean interface, easy to find what I need || SN:p
Real projects I could put in my portfolio. Got 2 interviews partly because of the dashboard project from the Tableau course || CC:p
Maria from support sorted out a double charge within a day, very polite || CS:p
the instructors reply to Q&A questions themselves, not some TA bot || IN:p
Captions are accurate even on the technical courses, really helps since english is my 2nd language || AX:p
Can pick up exactly where I left off on my laptop after watching on my phone || PT:p MA:p
very good courses || CC:p
The UX design course by Lena Hart - her feedback on the assignments was so detailed, felt like having a mentor || IN:p QZ:p
the coding exercises run in the browser so I don't need to install anything on my work laptop (which is locked down) || QZ:p
Variety. I've done excel, a bit of japanese and a photography course this year || CC:p
Annual plan discount during black friday made it a no brainer || PR:p
Honestly the video player is smooth, never buffers even on my crappy hotel wifi || VP:p
keyboard shortcuts in the player (J/K/L like youtube) 👌 || VP:p
Love the notes feature where you can timestamp a note in the video and jump back to it later || VP:p
Teaching style is very calm and clear. No hype, no "smash that like button" || IN:p
The learning paths take the guesswork out, I just follow the next thing || SN:p
Offline mode on the android app || DL:p MA:p
the course on negotiation was surprisingly practical, used the BATNA thing in my salary talk and got +8% || CC:p
Weekly study groups on discord are really motivating || CM:p
That the lessons are short enough to finish during nap time with a 2 yo running around 😅 || CC:p
Instructor for the React course updated it for React 19 within a couple months, thats rare || IN:p CC:p
The certificate looks professional, printed and framed it lol || CE:p
Free trial was long enough to actually decide (14 days) || PR:p
Dark mode in the app. my eyes thank you || MA:p
Search actually understands what I mean, typed "pivot tables" and got the right excel lessons not random stuff || SN:p
Peer reviews on projects - getting feedback from other learners in different countries is cool || CM:p QZ:p
Good selection of beginner courses. I had zero background in programming and didn't feel stupid || CC:p
Mobile app is fast and doesn't drain my battery like the other one I used || MA:p
the quizzes explain WHY the answer is wrong, not just a red X || QZ:p
Prof Raman. Just Prof Raman. Best ML teacher on the internet, fight me || IN:p
Nice that the certificate has a unique ID employers can verify || CE:p
Content is up to date, the cloud courses already reference services launched this year || CC:p
Transcripts next to the video so i can skim parts I already know || AX:p
the student discount, 50% off with my uni email || PR:p
Downloadable resources — cheat sheets, starter files, slide PDFs. Super handy || DL:p
My company pays for the Teams plan and the admin dashboard is great for tracking who's done what || PT:p
The intro lessons hook you in, the Spanish course had me speaking basic sentences on day 1 || CC:p
smooth onboarding, it asked what I wanted to learn and the recomendations were spot on || SN:p
Production quality is great, good audio, no echoey bedroom recordings || CC:p
Instructors seem to genuinely care. Mr. Adeyemi posted extra videos when lots of people got stuck on recursion || IN:p
the app remembers playback speed per course || MA:p
Very good value for money || PR:p
Certificates came instantly after finishing, no waiting || CE:p
Badges and the little confetti when you finish a module, silly but it works on me || PT:p
Forum moderators keep it friendly, no gatekeeping || CM:p
cheaper than the competition and honestly better || PR:p
Chromecast support, I watch the cooking courses on the TV while I cook || VP:p
Hands-on labs with real cloud sandboxes - no surprise AWS bill for me || QZ:p
Got promoted to senior analyst 4 months after finishing the SQL + Power BI path. Not saying it was all you guys but it def helped || CC:p
Great courses, great instructors || CC:p IN:p
Support chat answered in under 5 min on a sunday || CS:p
the playback is crisp in 1080p and you can drop to 360p when the connection is bad || VP:p
Assignments with (soft) deadlines keep me accountable || QZ:p
Accessibility — screen reader works well with the course pages, which is not common || AX:p
The UI. Simple, not cluttered with ads or upsells everywhere || SN:p
being able to try a couple of lessons for free before enrolling || PR:p
I like that courses show the last updated date so i know if its stale || SN:p
It works! I learned to code at 52. || CC:p
honestly the community. made 2 real friends in the cohort || CM:p
Instructor office hours live every friday || IN:p
the "resume" button on the home screen. Small thing, big difference || PT:p
Excel course content is excellent, very practical with real business examples || CC:p
mobile app widget showing my daily goal || MA:p PT:p
The Japanese course has native speakers recording the audio, pronunciation practice is legit || CC:p
Honestly can't think of much, its just solid. The data science path in particular || CC:p
I like how you can sort the Q&A by most upvoted, usually my question was already answered || CM:p
My kid uses it for the coding for teens courses and she's obsessed. that alone is worth the sub || CC:p PR:p
The player's 10 sec skip buttons and the auto-pause when I take my earbuds out || VP:p
support helped me move my progress from my personal account to my work account, didnt lose anything || CS:p
Love that I can download the slides AND the videos || DL:p
Instructor feedback on my capstone was really thoughtful, like 2 paragraphs, not just "good job" || IN:p QZ:p
Certificates are included with the subscription, other sites charge $49 each || CE:p PR:p
nice job on the recent app redesign, way faster to get to my courses || MA:p
the course "Personal Finance in Your 20s" changed how I handle money no joke || CC:p
Flexible. Paused my subscription for 3 months during exams, no penalty || PR:p
quizzes randomize the questions so retaking actually tests you || QZ:p
Easy to follow. Even the hard topics like neural nets are broken down well || CC:p
Honestly the thing I liked most is that the courses don't assume you're an idiot but they also don't assume you already know everything. I've tried 3 other platforms and either it was "this is a variable" for 4 hours or it jumped straight into stuff I'd never heard of. The Intermediate Python course here hit the sweet spot, every lesson built on the last one and the exercises were hard enough that I had to think but not so hard I gave up. Took me about 6 weeks doing an hour a night after work. || CC:p
Video keeps freezing at around the 3 minute mark on Chrome, have to reload the page every time. Very annoying when you're in the middle of something || VP:n
Some courses are SO outdated. The Angular one still uses version 8, half the code doesn't even compile anymore and the Q&A is just people asking why it doesn't compile || CC:n
price went up from $12 to $19 with like 2 weeks notice. not cool. || PR:n
app crashes whenever I open the quiz tab (Pixel 7, Android 14) || MA:n
quiz questions have typos and at least 2 of them have the wrong answer marked as correct. Reported it twice, nothing changed || QZ:n
Certificate has my name spelled wrong and there's no way to edit it myself || CE:n
Instructor reads off the slides in a monotone voice. I fell asleep. Literally. || IN:n
Search is useless. Searching "python" gives me a yoga course in the top 5?? || SN:n
Forums are a ghost town for anything that isn't a beginner course || CM:n
cancel subscription button is hidden like 5 menus deep, felt like a dark pattern || PR:n
So I was 80% through the Java Masterclass, like 34 hours in, and after the update last Tuesday the progress says 12%. All my completed quizzes are gone too. I emailed support, got an automated reply, then nothing for 5 days. I don't want to rewatch everything just to get the green checkmarks back for the certificate. This is the kind of thing that makes people cancel, please fix the sync and give us a way to manually mark lessons done. || PT:n CS:n CE:n
Downloads expire after 7 days even if I'm still subscribed, wtf || DL:n
No captions on half the older courses, I'm hard of hearing so those are basically unusable for me || AX:n
Support took 9 days to answer an email about a refund. Nine. || CS:n PR:n
Less fluff more content. A 20 min intro about "what you'll learn" is too much || CC:n
The player forgets my speed setting every single video 🙄 || VP:n
ios app logs me out like every other day || MA:n
Certificates aren't accredited so most employers don't care about them tbh || CE:n
Too many beginner courses, almost nothing advanced for data engineering || CC:n
Instructor never answers questions in the Q&A, there are posts from 2024 still unanswered || IN:n
Great, another "quiz" where every answer is "all of the above" 🙃 really testing my knowledge there || QZ:n
Teams plan is expensive for a 5 person company, there should be a small team tier || PR:n
Video quality drops to potato mode even on a fast connection and you can't manually force HD on the web || VP:n
App is a battery hog, 20% gone in a 40 minute lesson || MA:n
Quizzes are too easy, you can pass by just guessing. Then what's the point of the certificate || QZ:n CE:n
So many courses look the same, 6 different "Intro to Excel" with no way to tell which is better || SN:n
the course recommendations are terrible, I finished one watercolor course once and now its all art stuff || SN:n
auto renew charged me $179 for the annual without any reminder email || PR:n
Subtitles are out of sync by about 2 seconds on the mobile app || AX:n MA:n
Some instructors clearly just recorded their screen with a laptop mic and the air conditioner running || CC:n
There's no way to see how much of a course is left in hours, just percent || PT:n
please fix the player on Safari, fullscreen doesn't work and the controls disappear || VP:n
Peer graded assignments take forever, waited 3 weeks for 2 reviews so i could get my cert || QZ:n CE:n
lots of courses are just youtube-level content repackaged || CC:n
Wow, love paying for premium and still getting "upgrade to pro" popups every 10 min. Great experience. || PR:n
mobile app doesn't have the code exercises, so i can only do half the course on my phone || MA:n QZ:n
The discussion threads are impossible to navigate, no sorting, no search, 400 comments in one thread || CM:n
dont like the new UI update, took me 10 min to find my own courses || SN:n
Certificate pdf is low res and looks blurry when printed || CE:n
The mobile app needs serious work. It crashes on rotate, the downloads vanish after updates, and the video stutters for the first 10 seconds of every lesson. The web version is fine so I know you can do it. I'm on a Samsung A54 if that helps. || MA:n DL:n VP:n
Instructor's accent is very hard to follow and he mumbles, I rewound the same 30 seconds like 5 times || IN:n
Assignment instructions are vague, I spent more time figuring out what they wanted than doing the work || QZ:n
Way too expensive in my country. $19 a month is like a day's salary here, please do regional pricing || PR:n
Video won't load at all on my work network, probably firewall but other sites work fine || VP:n
The "project" at the end of the web dev course is literally a to-do list. Come on || CC:n
the streak counter broke when I traveled across timezones and I lost 120 days 😭 || PT:n
Live chat is just a bot that sends me help articles I already read || CS:n
Community is full of spam and people selling "answer keys" || CM:n
app UI is clunky on iPad, it's just the phone layout stretched || MA:n
Tried to get a refund within the 14 days and got bounced around between 3 people || CS:n PR:n
Some instructors upload a course and disappear. No updates, no answers || IN:n
videos have a 5 second branded intro on every single lesson, it adds up || VP:n
Filters are too limited. I want to filter by length, level AND last updated at the same time || SN:n
The final exam timer kept running when my connection dropped, failed because of it || QZ:n
the machine learning course is way too math heavy for something labelled beginner || CC:n
Trust me, nothing says "premium learning" like a video player that buffers on a 500 Mbps connection. || VP:n
The android app takes ages to open, like 10+ seconds on a decent phone || MA:n
Certificate doesn't show the hours or the skills covered, just the course title || CE:n
Instructors talk too fast and there are no chapter markers to rewind to || IN:n VP:n
search bar. fix it. || SN:n
marked lessons complete and they still show as incomplete, so my certificate is stuck at 97% || PT:n CE:n
progress doesnt sync between web and app || PT:n MA:n
definately need more advanced content, I've finished everything in the excel path and theres nothing after "intermediate" || CC:n
the quiz questions are recycled between courses, saw the exact same 10 questions in 2 different courses || QZ:n
Would be nice to have speeds above 2x, like 2.5x || VP:u
Add a family plan? || PR:u
Maybe group the courses into career tracks with an estimated total time || SN:u
Can you add Arabic subtitles || AX:u
It'd help to be able to download a whole section at once instead of lesson by lesson || DL:u
Integration with Google Calendar to schedule study time || PT:u
More courses on cybersecurity please || CC:u
Is there a way to transfer my certificates if I change my email? || CE:u
an apple watch app for reminders would be cool || MA:u
Could quizzes have a practice mode where it doesn't count? || QZ:u
Instructors could post a short summary at the end of each section || IN:u
Not sure what to improve, maybe more live sessions with the instructors || IN:u
Option to pay in INR || PR:u
Mentor matching would be a cool feature for the community || CM:u
Let us bookmark specific lessons || PT:u
Please add picture-in-picture in the iOS app || MA:u
Show the % of people who finished each course before I enroll || SN:u
Monthly progress summary by email || PT:u
I'd like an option to export my notes || VP:u
Would love a yearly "wrapped" style recap of what I learned || PT:u
Content is great but the video player on firefox is a nightmare || CC:p VP:n || I
Love the instructors, hate the price hike || IN:p PR:n || L
The courses themselves are solid, the app is buggy as hell || CC:p MA:n || I
certificates are nice but the quizzes are way too easy so they don't mean much || CE:p QZ:n || I
Community is helpful when you find the right thread, but the forum search is broken || CM:p SN:n || I
Prof Lindqvist is brilliant but the audio in her course is so quiet, I have to max out the volume and then my notifications blast my ears || IN:p CC:n || L
Offline downloads on the app are a lifesaver but there's no way to choose lower quality so one course ate 1.2GB of storage || DL:p MA:n || L
The quizzes are good, the instructors answer questions, but the forum feels dead || QZ:p IN:p CM:n || L
Learned a lot from the SQL course. Billing though... charged twice in March and it took 2 weeks to get the money back || CC:p PR:n || L
liked the video quality a lot, but the course I took (Docker basics) was half outdated || VP:p CC:n || L
Great progress tracking on desktop, the mobile app barely shows anything || PT:p MA:n || I
Content 10/10, certificates 2/10 (nobody recognizes them) || CC:p CE:n || L
Instructor knows his stuff but rambles, the lessons could be half the length || IN:p CC:n || I
Cheap and lots of courses, but quality is really hit or miss || PR:p CC:n || I
I like the app a lot but it really needs offline mode for iOS || MA:p DL:n || I
community and study groups are awesome. The certificates however look cheap || CM:p CE:n || L
Good courses but there should be captions on all of them, not just the new ones || CC:p AX:n || I
Website is easy to use, but progress tracking is confusing — "completed" vs "passed" vs "finished", wtf is the difference || SN:p PT:n || I
Liked the player's notes feature. Didn't like that the notes don't show up in the app || VP:p MA:n || L
The instructors are top notch and the price is fair, but jesus the android app needs work || IN:p PR:p MA:n || L
Good content, mediocre player, awful search || CC:p VP:n SN:n || I
Loved the course, the final project was a bit of a letdown though, felt rushed || CC:p QZ:n || L
Cert prep course was spot on and I passed, but the practice exams had questions that didn't match the current syllabus || CC:p QZ:n || L
I'll be honest, the content is mostly great — the Excel and Power BI stuff especially — but the platform around it feels like it hasn't been touched since 2021. Search returns junk, the forum looks like a 2008 phpBB board, and I still can't change the email on my account without contacting support. Fix the basics and I'd give it a 9. || CC:p SN:n CM:n || I
"""

COUNTRIES = (["United States"] * 30 + ["India"] * 18 + ["United Kingdom"] * 10 + ["Canada"] * 7
             + ["Germany"] * 5 + ["Australia"] * 5 + ["Nigeria"] * 4 + ["Philippines"] * 4
             + ["Brazil"] * 3 + ["Mexico"] * 3 + ["Spain"] * 2 + ["Netherlands"] * 2
             + ["South Africa"] * 2 + ["Pakistan"] * 2 + ["Kenya"] * 1 + ["Poland"] * 1)
PLANS = ["Plus (Monthly)"] * 40 + ["Plus (Annual)"] * 30 + ["Free Trial"] * 12 + ["Teams"] * 10 + ["Student"] * 8

COUNTRY_HINTS = [("INR", "India"), ("Dubai and Manila", "Philippines"),
                 ("day's salary", "Nigeria"), ("Arabic subtitles", "United Arab Emirates")]
PLAN_HINTS = [("Teams plan", "Teams"), ("company pays", "Teams"), ("work account", "Teams"),
              ("student discount", "Student"), ("uni email", "Student"),
              ("annual", "Plus (Annual)"), ("Annual plan", "Plus (Annual)"),
              ("Free trial", "Free Trial")]


def parse_bank():
    items = []
    for raw in BANK.strip().splitlines():
        parts = [p.strip() for p in raw.split("||")]
        text, codes = parts[0], parts[1]
        col = parts[2] if len(parts) > 2 else None
        aspects = []
        for tok in codes.split():
            c, s = tok.split(":")
            aspects.append({"aspect": CODES[c], "sentiment": SENT[s]})
        items.append((text, aspects, col))
    return items


def overall_of(aspects):
    s = {a["sentiment"] for a in aspects}
    if "positive" in s and "negative" in s:
        return "mixed"
    if "positive" in s:
        return "positive"
    if "negative" in s:
        return "negative"
    return "neutral"


def surface_noise(rng, text):
    """Light, sentiment-neutral surface variation (casing/trailing punctuation)."""
    r = rng.random()
    if r < 0.10 and text[0].isupper() and not text.startswith(("I ", "I'", "Prof", "Dr.", "Mr.", "Maria")):
        text = text[0].lower() + text[1:]
    elif r < 0.18 and text.endswith(".") and not text.endswith(".."):
        text = text[:-1]
    return text


def ratings(rng, overall):
    if overall == "positive":
        r, n = rng.choice([7, 8, 8, 9, 9, 9, 10, 10]), rng.choice([7, 8, 9, 9, 10, 10])
    elif overall == "negative":
        r, n = rng.choice([2, 3, 4, 4, 5, 5, 6, 6]), rng.choice([0, 1, 2, 3, 4, 5, 6, 6])
    elif overall == "mixed":
        r, n = rng.choice([5, 6, 6, 7, 7, 8]), rng.choice([4, 5, 6, 7, 7, 8])
    else:
        r, n = rng.choice([6, 7, 7, 8, 8, 9]), rng.choice([6, 7, 7, 8, 8, 9])
    if rng.random() < 0.05:  # real surveys have inconsistent raters
        r, n = min(10, r + 3), min(10, n + 3)
    return r, n


def response_id(rng):
    alphabet = string.ascii_letters + string.digits
    return "R_" + "".join(rng.choice(alphabet) for _ in range(15))


def build():
    rng = random.Random(SEED)
    bank = parse_bank()
    assert len(bank) == TARGET, f"bank has {len(bank)} items, expected {TARGET}"
    rng.shuffle(bank)

    wb = Workbook()
    ws = wb.active
    ws.title = "Responses"
    headers = ["Response ID", "Submitted At", "Country", "Plan", "Overall rating (1-10)",
               "How likely to recommend (0-10)", "What did you like most?", "What should we improve?"]
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="305496")
    widths = [20, 20, 16, 16, 12, 14, 70, 70]
    for i, w in enumerate(widths):
        ws.column_dimensions[chr(65 + i)].width = w

    start = datetime(2026, 9, 14, 8, 0, 0)
    t = start
    items = []
    for idx, (text, aspects, col) in enumerate(bank, 1):
        text = surface_noise(rng, text)
        overall = overall_of(aspects)
        if col is None:
            col = "L" if overall == "positive" else "I"
        t = t + timedelta(minutes=rng.randint(4, 420), seconds=rng.randint(0, 59))
        country = rng.choice(COUNTRIES)
        for k, v in COUNTRY_HINTS:
            if k in text:
                country = v
        plan = rng.choice(PLANS)
        for k, v in PLAN_HINTS:
            if k in text:
                plan = v
        r, n = ratings(rng, overall)
        empty = rng.choice(["", "", "", "-"])
        liked, improve = (text, empty) if col == "L" else (empty, text)
        ws.append([response_id(rng), t.strftime("%Y-%m-%d %H:%M:%S"), country, plan, r, n,
                   liked or None, improve or None])
        items.append({"id": f"r{idx:04d}", "text": text, "is_feedback": True,
                      "aspects": aspects, "overall": overall})
    for row in ws.iter_rows(min_row=2, min_col=7, max_col=8):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A2"
    wb.save(HERE / "input.xlsx")

    labels = {
        "dataset": "survey_xlsx",
        "domain": "online learning platform (courses, video player, instructors, certificates, pricing, mobile app, quizzes, community)",
        "format": "survey-tool XLSX export (sheet 'Responses'; one open-text answer per row in either 'What did you like most?' or 'What should we improve?')",
        "input_file": "input.xlsx",
        "taxonomy": [{"aspect": a, "description": d} for a, d in TAXONOMY],
        "items": items,
    }
    (HERE / "labels.json").write_text(json.dumps(labels, ensure_ascii=False, indent=2), encoding="utf-8")
    return labels


def verify(labels):
    wb = load_workbook(HERE / "input.xlsx", read_only=True)
    ws = wb["Responses"]
    cells = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        liked, improve = row[6], row[7]
        vals = [v for v in (liked, improve) if v not in (None, "", "-")]
        assert len(vals) == 1, f"row must have exactly one open-text answer: {row}"
        cells.append(str(vals[0]))
    items = labels["items"]
    fb = [i for i in items if i["is_feedback"]]
    assert len(cells) == TARGET == len(fb), (len(cells), len(fb))
    assert cells == [i["text"] for i in fb], "label text != cell text"
    tax = {t["aspect"] for t in labels["taxonomy"]}
    assert 8 <= len(tax) <= 14
    for i in fb:
        assert 1 <= len(i["aspects"]) <= 3 and all(a["aspect"] in tax for a in i["aspects"])
        wc = len(i["text"].split())
        assert 3 <= wc <= 120, (wc, i["text"])
    asp = Counter(a["aspect"] for i in fb for a in i["aspects"])
    shares = {k: v / len(fb) for k, v in asp.items()}
    top = max(shares.values())
    small = [k for k, v in shares.items() if v < 0.04]
    ov = Counter(i["overall"] for i in fb)
    multi = sum(1 for i in fb if len(i["aspects"]) > 1)

    print(f"survey_xlsx: {len(fb)} feedback items, {len(items) - len(fb)} noise items")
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
