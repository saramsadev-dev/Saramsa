"""Build the nps_txt evaluation dataset.

Domain: retail mobile-banking app. Output: input.txt (plain-text NPS verbatim export,
one response per line) and labels.json (reference labels). Deterministic: run from
this folder with
    ../../../.venv/Scripts/python.exe build.py
"""
import json
import random
import re
from collections import Counter

random.seed(4242026)

TARGET = 500

ASPECTS = {
    "PERF": ("App Performance & Stability", "crashes, freezes, slow loading, outages, bugs after updates"),
    "EASE": ("Ease of Use & Design", "navigation, layout, simplicity, visual design, accessibility"),
    "CS": ("Customer Service", "phone, chat and branch staff; how disputes and complaints are handled"),
    "FEES": ("Fees & Charges", "monthly, overdraft, ATM, foreign-transaction, wire and other fees"),
    "TRANSFER": ("Transfers & Payments", "sending money, P2P/Zelle, bill pay, direct deposit, transfer limits and speed"),
    "SEC": ("Login & Security", "logging in, Face ID/fingerprint, passwords, verification codes, fraud protection, lockouts"),
    "DEPOSIT": ("Mobile Check Deposit", "depositing checks by photo, rejections, holds and deposit limits"),
    "CARDS": ("Cards & Wallets", "debit/credit cards, freezing, replacements, virtual cards, Apple Pay/Google Pay"),
    "ALERTS": ("Notifications & Alerts", "push/text/email alerts for transactions, balances, payday, promotions"),
    "RATES": ("Savings & Interest", "interest rates, APY, CDs, savings accounts and savings tools"),
    "BUDGET": ("Budgeting & Insights", "spending categories, budgets, insights and money-management tools"),
    "BRANCH": ("Branches & ATMs", "branch locations and hours, ATM network and availability"),
}

WEIGHTS = {"PERF": 20, "EASE": 17, "CS": 13, "FEES": 11, "TRANSFER": 10, "SEC": 8, "DEPOSIT": 5,
           "CARDS": 4.5, "ALERTS": 3.5, "RATES": 3.2, "BUDGET": 2.2, "BRANCH": 2.6}

# Each line: SENTIMENT|text[|EXTRA_ASPECT:SENT,...]   N=negative P=positive U=neutral
BANK = {
"PERF": """
N|I'm a nurse and work nights, so I usually do my banking at 3 or 4am, which is apparently exactly when you do maintenance, because at least twice a month the app just says it's unavailable and I can't move money before my shift. I get that updates have to happen sometime but a little warning in the app would go a long way.
N|The app has gotten worse every year. It used to open instantly, now there's a splash screen, then a promo, then a loading screen, then it asks me to rate the app. By then I've forgotten why I opened it.
N|Bugs. My savings account vanished from the home screen for a whole week. Support said it was a "display issue". My heart dropped when I saw it.
N|Can't view check images in my transaction history anymore, it just spins forever.
N|App freezes whenever I open the card controls screen. Have to restart my phone.
N|Paid a bill, app showed an error, so I paid again. Turns out both went through. Now I'm waiting on a refund from the utility company.|TRANSFER:N
N|The Apple Watch app hasn't worked in months.
N|keeps saying no internet connection when I clearly have internet
N|Every time I open it there's another update to install before I can do anything.
N|Balance takes forever to update after a deposit, I never know what I actually have
N|App closes itself when I try to upload documents for my loan application. Tried 6 times.
N|The app is super laggy on my phone, takes a few seconds for every tap to register.
N|It worked great until the September update. Now it freezes on the accounts screen almost daily.
N|Downtime is way too frequent for a bank. This is my money, I need to be able to see it.
N|My transactions disappeared for two days and showed up again with no explanation. Nobody could tell me what happened.
N|I've had to reinstall the app four times this year. That's not normal.
N|Login screen just loops. Enter password, spinner, back to login.
N|The website works fine but the app has been broken for me for a month.
P|Never crashes, never logs me out unexpectedly, loads quickly. Exactly what a bank app should be.
P|I've used it on three different phones and it's been fast and stable on all of them.
P|They fixed the crashing issue I complained about last survey, so I'm bumping my score up.
P|honestly the most reliable app on my phone
P|Updates are smooth and I've never lost access when I needed it.
P|Even during the big holiday shopping weekend the app was quick.
U|The app is ok performance-wise. Sometimes slow in the mornings, otherwise fine.
U|Would be nice to know when maintenance is scheduled so I can plan around it.
N|App crashes every time I try to open my statements. Been like this for weeks.
N|the app is so slow to load my balance, sometimes 30 seconds of spinning
N|Constant crashes since the last update. Galaxy S22, reinstalled twice, still crashes the second I open transfers.
N|App was down on payday. Couldn't even see if my paycheck landed. Not the first time either.
N|It freezes on the splash screen half the time and I have to force close it and try again.
N|Every update breaks something. Last month it was the login, now the balance doesn't refresh unless I log out.
N|Tried to pay rent on the 1st and got "service unavailable" for two hours. Of all the days.
N|Too buggy. Transactions show up twice and then disappear, balance jumps around. Honestly makes me nervous about where my money is.
N|app keeps kicking me out mid transfer with an error. very stressful when its your rent money
N|Slow. Just slow. Everything takes three taps and five seconds of loading.
N|Worked fine for years, then the redesign made it crash constantly on my older iPhone.
N|Pending transactions take forever to show up, sometimes a full day after I used my card.
N|Seems like every Monday morning the app is down for "maintenance". Pick a better time please, people need their money on Mondays.
N|Statements won't download, I just get a blank PDF.
N|crashes crashes crashes
N|It logs me out randomly and says my session expired while I'm literally in the middle of using it.
N|The balance in the app was different from what the ATM said. Which one am I supposed to trust??
N|"Something went wrong, please try again later" is the screen I see most often in this app.
N|The app crashed in the middle of a transfer and I had no idea if the money went or not. Had to call to find out.
N|Unreliable on Android. The widget never updates and the app crashes when I switch between accounts.
N|There was an outage last Saturday that lasted most of the day. No explanation, no apology, nothing.
N|I'd give a 10 if the app didn't crash every other day
N|Love the new surprise outage feature, really keeps life exciting.
N|Great app if you enjoy staring at a loading wheel.
N|After the {ver} update the app won't open at all on my Pixel. Just a white screen.
N|Scrolling back through transactions is painfully slow and it only goes back 90 days anyway.
N|The app glitches constantly. Buttons don't respond, screens load half way, then it crashes.
N|Takes about 4 tries to log in on a good day because it keeps timing out.
N|The app was down for 3 days in August and you never said why. I was traveling and couldn't check anything.
N|app is garbage since the update. constant errors
N|Last time I tried to pay my credit card in the app it took my money but the payment didn't post for 5 days. Got a late notice from the card company.|TRANSFER:N
N|Half the time my recent transactions don't show and I have to pull to refresh like 10 times
N|The app drains my battery for some reason and it's always "updating" in the background.
P|The app has been rock solid for me, never had it crash once.
P|Fast and reliable, my balance is there in a second.
P|Much faster since the latest update, really noticed the difference.
P|Never had a problem with the app in 4 years. That's more than I can say for my old bank.
P|Super reliable. Always works when I need it, even at 2am at a gas station in the middle of nowhere.
P|app is quick and doesnt crash, which is all i ask
P|It just works. Every single time.
P|Way more stable than it was last year, nice job fixing it.
P|Transactions show up instantly. Love seeing the purchase pop up before I've even walked out of the store.
P|It loads fast even on my crappy rural signal.
U|Would be nice if the app worked offline, at least to show the last balance.
U|Does the app still support older iPhones? Mine is an 8 and I keep getting a warning.
U|Haven't had any problems with the app, but I don't use it much either.
""",
"EASE": """
P|I switched banks last year mostly because of how bad my old bank's app was, and this one is just so much nicer to use. Clean, quick, I can find everything, the transaction descriptions actually make sense instead of being a string of random codes, and I like that it doesn't try to sell me stuff every time I log in.
P|Even my grandpa uses it now, and he refused to touch online banking for 20 years.
P|Simple. Clear. Does what it says.
P|Love how easy it is to see everything in one place, checking, savings, my car loan.
P|The app is so easy I barely ever need to go to a branch anymore.
P|Clean interface and the transaction details are actually readable, with the merchant logo and location. Huge help.
P|Navigation is easy and everything has a clear label. No guessing.
P|The setup when I opened my account took 5 minutes on my phone. Easiest bank account I've ever opened.
P|User experience is top notch. Feels like a tech company made it, not a bank.
P|very easy to use and understand
P|Easy to pay bills, easy to check balance, easy everything
P|The large text option is a blessing for my eyes.
P|i like how simple it is, no confusing menus
P|Everything just makes sense in the app. My last bank's app felt like a maze.
P|Took about 2 minutes to figure out how everything works. Nice.
P|Opened a joint account with my wife entirely in the app, super smooth.
P|The app looks great and is easy for someone like me who isn't great with phones
P|Customizable home screen is great, I put my credit card and savings goal at the top.
N|I'm 74 and the new version is too complicated. The old one had big buttons for the things I actually use and now I have to ask my grandson to help me find things.
N|Too many steps to do simple stuff like download a statement.
N|Hate the new navigation bar at the bottom, the icons don't have labels so I'm always guessing.
N|The app looks nice but it's not practical. Pretty animations and you can't find the routing number.
N|The constant pop-ups asking me to try new features are so annoying.
N|Confusing. I accidentally moved money to savings twice because the buttons are so close together.
N|Why does the app open on a marketing page instead of my accounts?
N|Hard to read in bright sunlight, the gray text on white is way too faint.
U|Would be nice to be able to rearrange the accounts on the home screen.
U|Please add a Spanish language option, my parents would use it more.
U|It's okay. Some things are easy, some things are hidden.
U|Could use a search bar for settings.
P|Super easy to use, my 70 year old mom figured it out on her own.
P|Clean design, everything is where you'd expect it to be.
P|Very intuitive. I can check my balance and move money in about 10 seconds.
P|easy to use
P|simple and straightforward app
P|Love the dark mode, and the layout is clean.
P|Best banking app I've used and I've had accounts at four different banks.
P|Just easy. I don't have to think about it.
P|The new home screen with all my accounts on one page is great.
P|Easy to navigate, big buttons, good for my eyesight.
P|The app is honestly beautiful. Feels modern, not like a bank from 1998.
P|Everything I need is right there on the first screen.
P|So much easier to use than {competitor}'s app, which I also have.
P|The transaction search actually works! Found a charge from two years ago in seconds.
P|Love that I can rename my accounts and pick colors. Small thing but nice.
P|Easy to use and looks good.
P|Very user friendly
P|It's straightforward. No clutter, no ads pushing credit cards at me on every screen.
P|The redesign took me a week to get used to but now I actually prefer it.
P|great app, does everything i need it to
P|Easy enough for me and I'm terrible with technology.
P|My teenager and I both use it and neither of us has ever needed help figuring something out.
P|I like that I can do basically everything from my phone without calling anyone.
P|Big fan of the app, it's simple and quick and I use it every day
P|Intuitive app, nice layout, easy to find things
P|Everything is laid out logically, which I can't say for most bank apps.
N|The redesign is confusing. Took me ten minutes to find where to pay bills now.
N|Too many menus. Why is transfers hidden under "More"?
N|The app keeps pushing credit card offers and loans at me. I just want to see my balance.
N|Font is tiny and there's no way to make it bigger in the app. Hard for older folks like me.
N|The new layout is a downgrade. Everything takes more taps than before.
N|Screen reader support is poor, half the buttons just read as "button". I'm visually impaired and this matters a lot to me.
N|Cluttered home screen. Feels like an ad for the bank's other products.
N|Why do I need to tap 5 times to find my routing number?
N|the old app was better. bring back the old design
N|No landscape mode on tablet and the iPad version is just a stretched phone app.
N|I can never find anything. Settings are in three different places.
N|Whoever approved the new design never actually used it. Simple things are buried.
U|Would love a home screen widget that shows my balance.
U|It's fine. Does the job, nothing special.
U|Please add an option to hide balances on the home screen, for privacy when I'm out in public.
U|Average app, not bad not great.
U|It's a banking app. It works. That's all I need from it.
""",
"CS": """
P|I had a really stressful situation where someone opened a credit card in my name and the fraud specialist I spoke to, I think her name was Monique, walked me through every step, called me back twice to check in, and made sure everything was closed and reported. I didn't expect that level of care from a bank.
P|Every interaction with your staff has been positive. That's why I keep recommending you.
P|Called at 10pm on a Friday and a real person answered within two minutes. Amazing.
P|The branch manager in {city} helped me set up accounts for my small business and even followed up a week later.
P|The in-app chat replied in under a minute and solved my problem. Impressed.
P|Support actually called me back when they said they would. Rare these days.
P|Very helpful staff, they explained everything about the HELOC in plain English.
P|customer service is fantastic, never had a bad experience
P|They waived a late fee on my loan after a hospital stay, no questions asked.|FEES:P
P|Your phone reps are patient and kind, especially with my elderly mother.
N|Called about a duplicate charge, the rep said it would be reversed in 3 days. It's been 3 weeks. Called again, there's no record of my first call. So now I'm starting over and the merchant says it's too late. This is the kind of thing that makes people leave.
N|Your customer service is outsourced and it shows. Nobody can actually do anything except open a ticket.
N|Had to visit a branch for something that should have been a 2 minute phone call because support "doesn't have access to that".
N|Chat support takes 45 minutes to respond and then closes the chat if I don't reply within 2 minutes.
N|Nobody returns calls. I've left 3 voicemails for the loan officer.
N|Wait times on the phone have gotten ridiculous this year. Used to be 5 min, now it's an hour.
N|The branch employee told me one thing, the phone rep told me the opposite. Who do I believe?
N|Took a month and 6 phone calls to get a simple address change done.
N|Was treated like a criminal when I tried to deposit a large check at the branch.
N|i called 3 times and got 3 different answers
N|Fraud department was impossible to reach on a weekend while my account was being drained.|SEC:N
N|Support told me to uninstall and reinstall the app. That's their answer for everything.
N|Customer service seems to have no power to fix anything. Every answer is "I'll escalate that".
U|Haven't really dealt with customer service much. The few times were fine.
U|Would like to be able to book branch appointments in the app.
P|Called about a fraudulent charge on a Sunday and had it sorted in ten minutes. Excellent service.
P|The chat support is actually helpful, real people who know what they're doing.
P|Staff at the {city} branch are always friendly and remember my name.
P|Customer service went above and beyond when my wallet was stolen while I was traveling.
P|Every time I've called, someone picked up quickly and was polite.
P|The rep I spoke to (Denise) was amazing, fixed something my old bank would have taken weeks on.
P|Great customer service, always helpful
P|They refunded an overdraft fee without me even having to argue. Really appreciated that.|FEES:P
P|Disputed a charge and got provisional credit the same day.
P|Love that I can chat with an actual person in the app instead of a bot.
P|The mortgage team was so patient with all my first-time buyer questions.
P|Quick, friendly service both in branch and over the phone.
P|When I lost my job they helped me set up a payment plan on my loan without making me feel judged.
P|Customer service treats you like a person and not a number
N|Waited on hold for {mins} minutes to report my card stolen. Unacceptable for something that urgent.
N|The chatbot is useless and there's no easy way to reach a human.
N|Disputed a charge 6 weeks ago and still no resolution. Every time I call I get a different answer.
N|The reps clearly read from a script and can't actually help with anything.
N|Got transferred four times and then disconnected. Called back and had to start from scratch.
N|Branch staff were rude when I asked about closing a joint account after my divorce.
N|Support hours are terrible, nobody is available after 6pm or on Sundays.
N|Sent a secure message through the app two weeks ago. Still no reply.
N|They froze my account for "security review" and nobody could tell me why or for how long. Nine days without access to my own money.|SEC:N
N|I was told my issue was fixed three separate times. It wasn't.
N|customer service is a joke
N|Agent hung up on me when I asked for a supervisor.
N|Love spending my lunch break listening to your hold music. Truly the highlight of my week.
N|Was told my complaint would be escalated. Never heard back. That was in July.
N|The person in chat kept sending me FAQ links that had nothing to do with my question.
N|It took three weeks to get a replacement debit card and support couldn't even tell me where it was.|CARDS:N
N|The phone tree is a maze. Pressing 0 just repeats the menu.
U|Would be nice to have chat support available 24/7.
U|Haven't needed to contact support yet, so can't really say.
""",
"FEES": """
N|I've been with this bank for 15 years and I just found out I've been paying a $6 monthly "service fee" on an old savings account the whole time. That's over a thousand dollars. When I asked about it they said it's in the terms. Thanks for nothing.
N|Charged a fee to get a cashier's check for my apartment deposit. Every other bank I've had did this for free.
N|You charge $2.50 for a paper statement. I'm 81 and I don't do email. Feels like punishing older customers.
N|Overdraft fees are predatory. Three fees in one day on purchases under $10 each.
N|The "expedited card delivery" fee is outrageous when the card was lost because of your mailing mistake.|CARDS:N
N|Got charged a dormant account fee on an account I was literally using.
N|Fees went up and the service went down. Not a great trade.
N|$15 stop payment fee is way too much.
N|Why am I paying a fee to receive a wire?
N|Too many little fees everywhere. It adds up.
N|You charged me a foreign transaction fee on a purchase from a US website. Make it make sense.
N|Excessive fees, that's it. That's the reason.
P|No overdraft fees and they give me a grace period. Never going back to a big bank.
P|I love not paying a monthly fee just because my balance is low some months.
P|Free checking that's actually free, no gotchas so far after 3 years.
P|Zero fees on international card use, perfect for travel.
P|They reimbursed the ATM fee from another bank without me asking. Nice surprise.
P|No hidden fees, everything is clear upfront
U|What's the fee for a cashier's check? Couldn't find it.
U|It would help if fees showed up as a separate category in the app.
N|Charged a {fee} overdraft fee for being two dollars short for one day. Ridiculous.
N|Monthly maintenance fee went up again and I didn't get any notice.
N|$3 to use an out of network ATM plus whatever the ATM itself charges. Adds up fast.
N|Foreign transaction fees are a rip off. {competitor} charges nothing.
N|Hidden fees everywhere. Paper statement fee, wire fee, even a fee to close the account.
N|Got hit with three overdraft fees in one day because of the order you process transactions. Feels intentional.
N|fees fees fees
N|Too many fees for a basic checking account. Moving to a credit union.
N|Charged a fee for "low balance" on my savings. It's a savings account, the whole point is it's low sometimes lol
N|$30 to send a wire in 2026 is insane.
N|The instant transfer fee keeps creeping up. It was free when I joined.|TRANSFER:N
N|Thanks for the $12 monthly fee for the privilege of having a checking account with you.
N|Minimum balance to avoid the monthly fee is now $1,500. Not realistic for a lot of people.
N|They charged me {fee} for a returned payment that was caused by their own system error, and it took two calls to get it reversed.|CS:N
N|Paying $10 for a debit card replacement when it was your chip that failed is not ok.|CARDS:N
N|fees are way too high compared to online banks
N|I keep getting charged for things I never signed up for, like "account protection plus".
N|Overdraft fees on a $4 coffee. You made $35 off my bad week. Thanks.
P|No monthly fees, no minimum balance. That's why I switched.
P|They stopped charging overdraft fees, which honestly earned my loyalty.
P|No foreign transaction fees on the debit card. Used it all over Portugal this summer without paying a cent extra.
P|Love that ATM fees get refunded at the end of the month.
P|Free account, free transfers, no nonsense.
P|No fees at all!!
P|Finally a bank that isn't nickel and diming me.
P|The fee-free overdraft buffer has saved me more than once before payday.
U|Please make the fee schedule easier to find in the app.
U|Would like a heads up before a fee is charged, not after.
""",
"TRANSFER": """
N|I was buying a used car and needed to send $8,000 to the seller and the app limit is $2,500 a day, so I tried to call to get it raised, sat on hold for 40 minutes, got told I need to come into a branch, the branch near me closed at 4, so I lost the car. I'm not exaggerating, I lost the car.|CS:N
N|Zelle limit is too low for paying rent. I have to split it over two days and my landlord hates it.
N|Bill pay takes 5 business days to deliver an electronic payment. Electronic!
N|ACH transfers to my brokerage get flagged and held every single time.
N|Transfer history is hard to read, can't tell what's pending and what's done.
N|Can't send money to anyone who isn't already enrolled with Zelle, which is half my family.
N|Recurring transfers stopped working without any notice. My savings plan just quietly stopped.
N|Wire transfers have to be set up in person. Who does that anymore?
N|My refund from a merchant took a week to show up even though they said they sent it.
N|Direct deposit switch form was a pain, had to print and fax it. Fax!
P|Splitting bills with my roommates through the app is effortless.
P|Paid my contractor by Zelle straight from the app and he had it before I hung up.
P|Love that external transfers are next-day now. Used to take forever.
P|Bill pay reminders and autopay mean I haven't paid a late fee in two years.
P|Setting up direct deposit was super easy, the app gave me a prefilled form.
P|Sending money abroad to my mom is quick and cheaper than the remittance places.
P|getting my paycheck early every other week is clutch
P|The scheduled transfers feature basically runs my budget for me.
U|Would like to be able to name my recurring transfers so I know what each one is for.
U|Can you show the expected arrival date when I send a transfer?
N|Transfers to my other bank take 3-5 business days. It's 2026, why?
N|Daily transfer limit of $2,500 is way too low. Couldn't pay my contractor in one go.
N|Bill pay sent my rent late and I got a late fee from my landlord.
N|Zelle payments keep getting stuck in "pending" for hours.
N|Can't schedule recurring transfers on specific dates, only weekly or monthly starting today.
N|Adding a new payee requires calling the bank. Why can't I just do it in the app?
N|My direct deposit hits two days later than my coworkers who bank elsewhere.
N|Sent money to the wrong account and there's no way to cancel a transfer once it's sent, not even 30 seconds later.
N|International transfers are a nightmare. Took 8 days to reach my family in Manila and the exchange rate was terrible.|FEES:N
N|My paycheck sat in pending all weekend. Cmon.
N|linking my external account failed 4 times with no error message
N|Transfers between my own accounts aren't even instant. Weird.
N|Bill pay randomly deleted two of my saved payees and I only noticed when my electric bill went unpaid.
P|Instant transfers to friends are great, splitting dinner is so easy.
P|Getting paid two days early with direct deposit is amazing.
P|Bill pay is simple and I never miss a payment anymore.
P|Sending money to my daughter at college takes seconds.
P|I schedule all my bills for the 1st and forget about it. Love it.
P|Zelle built right into the app works perfectly.
P|early direct deposit!!! best feature by far
P|Moving money between checking and savings is instant, which helps me not overdraft.
P|Paying back friends is easier than Venmo now.
P|Wire transfer for my house closing went through same day with no drama.
U|Please add the option to send money internationally from the app.
U|Would be great if I could raise my transfer limit temporarily from the app.
U|Can you add a way to split a payment between multiple people?
""",
"SEC": """
N|They locked my account while I was traveling abroad, even though I'd set a travel notice. Had to call internationally to unlock it, which cost me $40 in roaming fees, and the agent asked me security questions I set up 12 years ago that I couldn't possibly remember.|CS:N
N|SMS codes are not secure and you still don't offer anything else.
N|The app logs me out after one minute of inactivity. I can't even read my statement before it kicks me out.
N|Passwords have to be changed constantly and I can't reuse the last 10. So I write them down. Great security.
N|I got a fraud alert text that looked exactly like a scam. I had no idea if it was really you.
N|Security questions are so 2005. Please get rid of them.
N|Biometric login keeps turning itself off and I have to set it up again every few weeks.
N|Two-factor codes take forever on my carrier, sometimes they don't arrive at all.
P|I like how they text me to confirm when I log in from a new device.
P|Card controls let me block international transactions when I'm not traveling, which gives me peace of mind.|CARDS:P
P|My account was compromised at my old bank, never had a single issue here. Feels safe.
P|The fraud alerts are fast and accurate, haven't had a false alarm in ages.
P|Logging in with Face ID takes a second and I never have to remember passwords.
U|Would be nice to see a list of devices logged into my account.
U|Is there a way to set up a trusted contact in case something happens to me?
N|The verification code text takes 5 minutes to arrive every single time I log in.
N|Face ID stopped working after the update so now I have to type my password every time.
N|Locked out after 3 wrong password attempts and had to call to unlock it. Way too strict.
N|They make me change my password every 90 days. Annoying, and not even best practice anymore.
N|My card got blocked for fraud on vacation even though I set a travel notice. Stuck at a hotel with no way to pay.|CARDS:N
N|The app asks for a code every time I open it, even on the same phone I've used for years.
N|Can't log in when I'm abroad because the code goes to my US number.
N|Someone got into my account and changed my email and nobody caught it. Very disappointed in the security.
N|Fingerprint login works maybe half the time.
N|Password rules are absurd. Max 12 characters and no special characters?? That's less secure, not more.
N|Got locked out for "suspicious activity" for logging in from my new phone. Took a branch visit with ID to fix.
P|Face ID login is quick and I feel like my money is safe.
P|The fraud team caught a weird charge before I even noticed it and called me within minutes.
P|Love being able to lock my card instantly in the app if I misplace it.|CARDS:P
P|I feel very secure with the two-step verification and the login alerts.
P|Fingerprint login is so convenient.
P|They flagged a phishing text pretending to be them and warned me right away. Saved me from losing $900.
P|quick login with face id and never had any security issues
U|Please support authenticator apps instead of SMS codes.
U|Would like the option to use a hardware security key.
""",
"DEPOSIT": """
N|Had a check from my grandma for my birthday and the app rejected it 7 times for "endorsement not detected" even though I signed it exactly like the instructions show. Ended up driving 30 minutes to a branch.
N|Mobile deposits over $500 get held for a week. Not useful for paychecks.
N|The deposit screen crashes when I take the photo of the back of the check.|PERF:N
P|Mobile deposit is great, I deposit my side gig checks right from the coffee shop.
P|Check deposit is quick and the funds are available faster than at my old bank.
P|Took a photo, done. Money was there the next day.
U|Can you raise the mobile deposit limit for long-time customers?
U|Wish mobile deposit worked for money orders too.
N|Mobile deposit keeps rejecting my checks saying the image is blurry. It's not blurry.
N|Hold on mobile deposits is 5 business days. For a paycheck!
N|Mobile deposit limit is only $2,000 a day. Had a $3,500 check and had to drive to a branch.
N|The camera for check deposit won't focus on my phone, I end up trying ten times.
N|Deposited a check in the app, it said accepted, then three days later it got returned with no reason given.
N|The check deposit option disappeared from the menu after the update.
P|Depositing checks with my phone is so easy, haven't been inside a branch in years.
P|Mobile check deposit is fast, the money is available the next morning.
P|Love the check deposit feature, takes 20 seconds.
P|The auto-capture for check photos works great.
P|mobile deposit is a lifesaver for my small business
U|What's the cutoff time for mobile deposits to count same day? I can't find it anywhere in the app.
""",
"CARDS": """
N|My card was compromised twice this year and both times it took over two weeks to get a replacement, during which I had no way to pay for anything except cash. You really need instant virtual cards for this situation.
N|Contactless doesn't work on my card half the time, have to insert it anyway.
N|Card was declined at the gas station because it "looked suspicious". It was a gas station I've used for 5 years.
P|Being able to change my PIN in the app is so convenient.
P|Added the card to Google Wallet in seconds.
P|Love that I can set spending limits on my kid's debit card from my phone.
U|Would love the option for a card without the number printed on it.
U|Can I get a second card for my partner on the same account?
N|Still no Google Pay support?? Every other bank has it.
N|My replacement card took three weeks to arrive.
N|Card keeps getting declined at random stores even with money in the account.
N|Debit card chip stopped working after six months. Second one this year.
N|Can't see my card number in the app, so I can't shop online until the physical card shows up.
P|Apple Pay works perfectly and I can freeze my card from the app in one tap.
P|The virtual card number in the app is great for online shopping.
P|Got my new card in two days after reporting the old one lost.
P|Love the metal card lol
U|Can I choose a custom design for my debit card?
""",
"ALERTS": """
N|I get a notification every time I open the app asking me to turn on notifications. Stop.
N|Large transaction alerts never fire for me, I've tested it.
P|Got a text within seconds when someone tried to use my card in another state. Saved me a lot of hassle.|SEC:P
P|Balance alerts every morning are perfect, I always know where I stand.
U|Please let me get alerts by email instead of text.
U|Would like an alert when a recurring subscription charges more than last month.
N|The low balance alert came AFTER I overdrafted. What's the point.
N|Way too many promo notifications. I turned them off and they keep coming.
N|Transaction alerts stopped working on my phone two months ago.
N|Alerts arrive hours late, useless for spotting fraud.
P|Instant notifications for every purchase are great, I always know what's going on.
P|Low balance alerts have saved me from overdrafting multiple times.
P|Love the payday notification. Small thing but it makes me smile.
P|The large purchase alerts are really useful, caught my teenager buying game skins lol
U|Would like to choose which notifications I get, like only purchases over $50.
""",
"RATES": """
N|My savings account earns basically nothing while my credit card interest is 27%. Make it make sense.
N|Rate on my CD auto-renewed at a much lower rate and nobody told me.
P|Opened a 12 month CD in the app in like 2 minutes at a good rate.
P|The high yield savings rate is solid and it's linked right to my checking.
U|Do you offer a high yield savings account? Couldn't find one in the app.
U|Please show how much interest I've earned this year on the home screen.
N|Savings rate is pathetic, {rate}. Online banks are paying 10x that.
N|You raised rates for new customers only. Loyal customers are stuck with the old rate.
N|CD rates are not competitive at all.
N|Interest on savings is basically zero.
P|Great interest rate on the high yield savings, beats most online banks.
P|The savings goals with round-ups are great, saved $400 this year without noticing.
P|Good APY and no hoops to jump through to get it.
U|Would be nice to have more CD term options.
""",
"BUDGET": """
N|The insights screen just tells me I spent money. Yes, I know. Give me something actually useful.
P|The subscription tracker found 3 subscriptions I forgot about. Saved me $40 a month.
P|The weekly spending summary is genuinely useful.
U|Would be nice to tag transactions with my own labels.
N|Spending categories are wrong half the time, my groceries show up as "entertainment".
N|The budgeting tool is too basic, can't even set custom categories.
P|The spending insights showed me how much I spend on takeout. Embarrassing but useful.
P|Love the monthly spending breakdown, I use it instead of a separate budgeting app now.
P|The budgets feature is surprisingly good.
U|Would love an export to a spreadsheet for my own budgeting.
U|Please add the option to set a monthly budget per category.
""",
"BRANCH": """
N|Only one branch in my whole county and it's always packed on Saturday mornings.
N|The ATM ate my card and the branch was closed.|CARDS:N
P|Branch staff are great and the ATM network is huge.
P|There's an ATM inside my grocery store, super convenient.
U|Would be nice if the ATM finder in the app showed which ones take deposits.
N|They closed my local branch and now the nearest one is 40 minutes away.
N|ATMs near me are always out of cash on weekends.
N|Branch hours are 9 to 4 on weekdays only. Who can make that?
N|Hard to find in-network ATMs when traveling.
P|ATMs everywhere, never have to pay to get cash.
P|Love that the branch is open on Saturdays.
U|Need more ATMs in {city}.
""",
}

SLOTS = {
    "fee": lambda: random.choice(["$35", "$34", "$29", "$36", "$15"]),
    "rate": lambda: random.choice(["0.01%", "0.05%", "0.1%", "0.25%"]),
    "competitor": lambda: random.choice(["Chime", "Ally", "SoFi", "Capital One", "Revolut", "Chase", "my credit union",
                                         "Wells Fargo", "Discover", "Cash App"]),
    "city": lambda: random.choice(["Tucson", "Dayton", "Fresno", "Boise", "Raleigh", "Spokane", "El Paso", "Toledo",
                                   "Main St", "downtown"]),
    "mins": lambda: random.choice(["45", "50", "70", "90", "35", "40"]),
    "ver": lambda: random.choice(["7.4.0", "7.4.2", "7.5.1", "8.0"]),
}


class Fill(dict):
    def __missing__(self, key):
        return SLOTS[key]()


def fill(s):
    return s.format_map(Fill())


PROPER = {"I", "I'm", "I've", "I'd", "I'll", "Face", "Zelle", "Apple", "Google", "Venmo", "ATM", "ATMs", "CD", "APY",
          "Denise", "Monday", "July", "August", "Portugal", "Manila", "Android", "Galaxy", "Pixel"}


def safe_lower(s):
    w = re.split(r"[\s,.!?:]", s, maxsplit=1)[0]
    if not w or w in PROPER or (len(w) > 1 and any(c.isupper() for c in w[1:])) or not w[0].isalpha():
        return s
    return s[0].lower() + s[1:]


MISSPELL = {"receive": "recieve", "definitely": "definately", "separate": "seperate", "really": "realy",
            "because": "bc", "which": "wich", "until": "til", "you": "u", "your": "ur", "please": "pls",
            "doesn't": "doesnt", "can't": "cant", "don't": "dont", "it's": "its", "I'm": "im", "the": "teh",
            "though": "tho", "awesome": "awsome", "convenient": "convinient", "transfer": "tranfer",
            "account": "acount", "customer": "costumer", "minutes": "mins", "probably": "prob"}


def add_typo(s):
    words = list(re.finditer(r"[A-Za-z']+", s))
    cands = [m for m in words if m.group(0) in MISSPELL or m.group(0).lower() in MISSPELL]
    if cands and random.random() < 0.7:
        m = random.choice(cands)
        rep = MISSPELL.get(m.group(0)) or MISSPELL[m.group(0).lower()]
        return s[:m.start()] + rep + s[m.end():]
    longw = [m for m in words if len(m.group(0)) >= 6 and m.group(0).islower()]
    if not longw:
        return s
    m = random.choice(longw)
    w = m.group(0)
    i = random.randint(1, len(w) - 3)
    return s[:m.start()] + w[:i] + w[i + 1] + w[i] + w[i + 2:] + s[m.end():]


CORES = {}
for code, block in BANK.items():
    for line in block.strip().splitlines():
        parts = line.split("|")
        extra = [tuple(t.split(":")) for t in parts[2].split(",")] if len(parts) > 2 else []
        CORES.setdefault((code, parts[0]), []).append({"text": parts[1], "aspect": code, "sent": parts[0], "extra": extra})

_cycles = {}


def draw(code, sent):
    key = (code, sent)
    if not _cycles.get(key):
        # long verbatims are distinctive, so they are only used once; short ones may recur
        lst = [c for c in CORES[key] if not c.get("used") or len(c["text"].split()) <= 22]
        random.shuffle(lst)
        _cycles[key] = lst
    c = _cycles[key].pop()
    c["used"] = c.get("used", 0) + 1
    return c


def pick_aspect(sent, exclude=()):
    opts = [(a, w) for a, w in WEIGHTS.items() if (a, sent) in CORES and a not in exclude]
    r = random.uniform(0, sum(w for _, w in opts))
    for a, w in opts:
        r -= w
        if r <= 0:
            return a
    return opts[-1][0]


SMAP = {"N": "negative", "P": "positive", "U": "neutral"}

PRE = {
    "P": ["Honestly, ", "Mainly because ", "Simple: ", "Overall ", "Because ", "Short answer: ", "Mostly that ",
          "I'd say ", "For me it's that "],
    "N": ["Honestly ", "Where do I start. ", "Because ", "Mainly ", "Ugh. ", "Simple: ", "Well, ", "Sorry but "],
    "U": ["Not much to say. ", "Hmm. ", "Suggestion: ", "Idk, "],
}
SUF = {
    "P": [" Would recommend.", " 10/10", " Keep it up!", " 😊", " 👍", " Recommended you to my sister.",
          " Been with you 6 years and counting.", " Thank you!", " ❤️", " That's why the 9.", " Couldn't ask for more.",
          " 🙌", " Wouldn't go anywhere else.", " Happy customer here."],
    "N": [" Fix this and I'd give you a 9.", " Thinking about switching to {competitor}.", " That's why the low score.",
          " 😡", " Very disappointed.", " Seriously considering closing my account.",
          " Been a customer 12 years and this is how you treat us.", " 🙄", " Do better.", " Not impressed.",
          " So frustrating.", " Ridiculous."],
    "U": [" That's about it.", " Otherwise it's fine.", " Nothing else really.", " Thanks."],
}
CONTEXT = [
    "Been banking here since college.", "I use the app pretty much daily for my small business.",
    "Switched over from {competitor} about two years ago.", "My wife and I share a joint account.",
    "I'm a student so I don't have much money in there anyway.", "Customer for almost 20 years.",
    "Mostly use it to pay bills and check my balance.", "I only opened the account last spring.",
    "I'm retired and not very techy.", "I travel a lot for work.", "This is my main checking account.",
    "Use it on an iPhone 13.", "Using it on a Samsung.", "Just being honest.", "That's my two cents.",
    "Get paid every Friday so I'm in the app a lot.", "I also have my mortgage with you.",
    "I have accounts at two banks and compare them a lot.", "I run a food truck and this is my business account.",
    "My parents bank here too, that's how I ended up here.",
]
CONN_TO_NEG = [" but ", ". But ", ". However, ", " - only complaint is ", ". My only gripe: ", ". On the other hand, ",
               ". Downside: ", " BUT "]
CONN_TO_POS = [". Although, ", ". To be fair, ", ". On the plus side, ", " but ", ". Still, "]
CONN_SAME = [". Also ", " and ", ". ", ", plus ", " & ", ". And ", ". Oh and ", " - also "]


def join(a, b, conn):
    if conn[0] in ".,&-" or conn.startswith(" but") or conn.startswith(" and"):
        a = a.rstrip(".!")
    if conn.endswith((", ", " but ", " and ", " is ", " - also ", "plus ", "& ", " BUT ")):
        b = safe_lower(b)
    return a + conn + b


def plan_item():
    if random.random() < 0.18:
        if random.random() < 0.62:
            sents = ["N", "P"]
            random.shuffle(sents)
        else:
            sents = random.choice([["P", "P"], ["P", "P"], ["N", "N"], ["N", "N"], ["P", "U"], ["N", "U"]])
    else:
        sents = [random.choices(["P", "N", "U"], weights=[50, 37, 13])[0]]
    cores, used = [], set()
    for s in sents:
        a = pick_aspect(s, exclude=used)
        c = draw(a, s)
        used.add(a)
        used.update(x for x, _ in c["extra"])
        cores.append(c)
    return cores


def compose(cores):
    labels = {}
    for c in cores:
        for a, s in [(c["aspect"], c["sent"])] + c["extra"]:
            labels.setdefault(a, s)
    ss = set(labels.values())
    overall = "mixed" if {"N", "P"} <= ss else "negative" if "N" in ss else "positive" if "P" in ss else "neutral"

    text = fill(cores[0]["text"])
    if len(cores) > 1:
        if overall == "mixed":
            conn = random.choice(CONN_TO_NEG if cores[1]["sent"] == "N" else CONN_TO_POS)
        else:
            conn = random.choice(CONN_SAME)
        text = join(text, fill(cores[1]["text"]), conn)
    lead = cores[0]["sent"]
    last = cores[-1]["sent"]
    reused = cores[0].get("used", 0) > 1
    if reused and random.random() < 0.85:
        ctx = fill(random.choice(CONTEXT))
        text = (ctx + " " + text) if random.random() < 0.5 else (text.rstrip() + ("" if text[-1] in ".!?" else ".") + " " + ctx)
    elif random.random() < (0.5 if reused else 0.15):
        text = random.choice(PRE[lead]) + safe_lower(text)
    if random.random() < (0.6 if reused else 0.25):
        text = text + fill(random.choice(SUF[last]))
    if random.random() < 0.18:
        text = add_typo(text)
    r = random.random()
    if r < 0.2:
        text = text.lower()
    if random.random() < 0.3 and text[-1] == ".":
        text = text[:-1]
    if lead == "P" and random.random() < 0.06:
        text = text.rstrip(".") + "!!"
    return text, labels, overall


HEADER = [
    "NPS Survey Q3 2026 - verbatims",
    "Question: What is the main reason for your score?",
    "Source: in-app survey (iOS + Android), fielded Jul 1 - Sep 30, 2026",
]
FOOTER = ["--- end of export ---"]
NONRESP = ["N/A", "no comment", "n/a", "-", "nothing", ".", "No comment.", "none", "Nothing to add", "?", "na",
           "No comment", "N/A", "idk", "nothing really", "no", "...", "n/a", "Prefer not to say", "no comment"]


def build():
    fb = []
    while len(fb) < TARGET:
        text, labels, overall = compose(plan_item())
        nw = len(text.split())
        if 3 <= nw <= 120 and "\n" not in text:
            fb.append((text, labels, overall))
    rows = [("fb", f) for f in fb]
    for nr in NONRESP:
        rows.insert(random.randint(0, len(rows)), ("noise", nr))

    lines, items = [], []
    idx = 0

    def add_noise(t):
        nonlocal idx
        idx += 1
        items.append({"id": f"n{idx:04d}", "text": t, "is_feedback": False, "aspects": [], "overall": "neutral"})

    for h in HEADER:
        lines.append(h)
        add_noise(h)
    lines.append("")
    lines.append("")
    for kind, f in rows:
        idx_text = f if kind == "noise" else f[0]
        lines.append(idx_text)
        if kind == "noise":
            add_noise(f)
        else:
            idx += 1
            text, labels, overall = f
            items.append({"id": f"n{idx:04d}", "text": text, "is_feedback": True,
                          "aspects": [{"aspect": ASPECTS[a][0], "sentiment": SMAP[s]} for a, s in labels.items()],
                          "overall": overall})
    lines.append("")
    for ft in FOOTER:
        lines.append(ft)
        add_noise(ft)
    with open("input.txt", "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")
    out = {
        "dataset": "nps_txt",
        "domain": "retail mobile-banking app",
        "format": "plain-text NPS verbatim export, one response per line with header lines",
        "input_file": "input.txt",
        "taxonomy": [{"aspect": n, "description": d} for n, d in ASPECTS.values()],
        "items": items,
    }
    with open("labels.json", "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    return items


def verify(items):
    with open("input.txt", encoding="utf-8") as fh:
        file_lines = [l.rstrip("\n") for l in fh if l.strip()]
    assert file_lines == [it["text"] for it in items], "file lines and label texts differ"
    fb = [it for it in items if it["is_feedback"]]
    n = len(fb)
    assert n == TARGET, n
    names = {nm for nm, _ in ASPECTS.values()}
    asp = Counter()
    for it in fb:
        assert 1 <= len(it["aspects"]) <= 3
        for a in it["aspects"]:
            assert a["aspect"] in names
            asp[a["aspect"]] += 1
    print(f"items: {len(items)}  feedback: {n}  noise: {len(items) - n} ({(len(items) - n) / len(items):.1%})")
    print("aspect counts (items mentioning):")
    for nm, c in asp.most_common():
        print(f"  {nm:28s} {c:4d}  {c / n:5.1%}")
    top = max(asp.values()) / n
    small = sum(1 for nm in names if asp[nm] / n < 0.04)
    print(f"top aspect share {top:.1%} (want 18-30%), aspects under 4%: {small} (want >=2)")
    ov = Counter(it["overall"] for it in fb)
    print("overall:", {k: f"{v} ({v / n:.0%})" for k, v in ov.most_common()})
    print("aspect-level sentiment:", dict(Counter(a["sentiment"] for it in fb for a in it["aspects"])))
    multi = sum(1 for it in fb if len(it["aspects"]) > 1)
    print(f"multi-aspect items: {multi} ({multi / n:.0%})")
    wc = [len(it["text"].split()) for it in fb]
    print(f"words per item: min {min(wc)} max {max(wc)} mean {sum(wc) / n:.0f}")
    toks = [set(re.findall(r"[a-z0-9']+", it["text"].lower())) for it in fb]
    dup = set()
    for i in range(n):
        for j in range(i + 1, n):
            u = len(toks[i] | toks[j])
            if u and len(toks[i] & toks[j]) / u >= 0.75:
                dup.add(j)
    print(f"near-duplicates (Jaccard>=0.75): {len(dup)} ({len(dup) / n:.1%})")
    assert 0.18 <= top <= 0.30 and small >= 2
    assert len(dup) / n <= 0.10


if __name__ == "__main__":
    verify(build())
