"""Deterministic generator for the `app_reviews_csv` evaluation dataset.

Domain: "Swiftbite", a (fictional) food-delivery mobile app.
Format: app-store review export CSV
        review_id,date,store,app_version,rating,reviewer,title,review_text

Run from this folder:  ../../../.venv/Scripts/python.exe build.py
Writes input.csv and labels.json, then verifies and prints a summary.
"""
import csv
import json
import random
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

SEED = 20261031
random.seed(SEED)
HERE = Path(__file__).resolve().parent
TARGET_FEEDBACK = 1000
NOISE_COUNT = 31

# --------------------------------------------------------------------------
# Taxonomy
# --------------------------------------------------------------------------
TAXONOMY = {
    "AP": ("App Performance", "crashes, freezes, bugs, login problems, slowness or failed checkouts in the app"),
    "DT": ("Delivery Time", "how long orders take to arrive; late or early arrival vs. the promised ETA"),
    "OA": ("Order Accuracy", "missing, wrong or swapped items; special instructions ignored"),
    "CS": ("Customer Support", "help chat / support agents: responsiveness, helpfulness, resolution"),
    "RP": ("Refunds & Payments", "refunds, credits, double charges, card/payment failures, payment methods"),
    "FQ": ("Food Quality", "temperature, freshness, taste and condition of the food on arrival"),
    "RD": ("Rider / Courier", "courier behaviour, professionalism, communication, finding the address"),
    "PF": ("Pricing & Fees", "menu markups, delivery fees, service fees, small-order fees, surge pricing"),
    "PR": ("Promotions & Offers", "promo codes, coupons, discounts, referral credits, loyalty rewards"),
    "TR": ("Order Tracking", "live map, order status updates, ETA notifications"),
    "UI": ("Ease of Use", "navigation, search, menus, checkout flow, overall usability and design"),
    "RS": ("Restaurant Selection", "variety and availability of restaurants and cuisines in the user's area"),
    "PK": ("Packaging", "spills, leaks, sealing, bags and packaging quality/waste"),
    "SB": ("Swiftbite Plus Membership", "the paid subscription: its benefits, value, billing and cancellation"),
}

# --------------------------------------------------------------------------
# Slot fillers
# --------------------------------------------------------------------------
SLOTS = {
    "mins": ["45 minutes", "50 min", "55 minutes", "over an hour", "70 mins", "80 minutes", "an hour and a half",
             "almost 2 hours", "1h 40m", "95 minutes", "65 min", "75 minutes"],
    "fastmins": ["15 minutes", "18 min", "20 minutes", "22 mins", "under 25 minutes", "12 minutes", "half an hour",
                 "25 min", "17 minutes"],
    "eta": ["25 min", "30 minutes", "20-30 min", "35 minutes", "15-25 mins", "40 min"],
    "amount": ["$18.40", "$32.75", "$27", "$41.20", "$23.99", "$56.10", "$14.85", "$38", "$61.45", "$19.30",
               "$47.60", "$29.15"],
    "small": ["$4.50", "$6.20", "$8", "$3.75", "$11.40", "$9.99", "$7.25", "$5.60"],
    "fee": ["$3.99", "$5.49", "$6.99", "$4.49", "$7.99", "$2.99"],
    "item": ["chicken tikka masala", "large pepperoni", "pad thai", "fries", "drinks", "burrito bowl", "garlic naan",
             "milkshake", "spicy tuna roll", "wings", "side salad", "dipping sauces", "cheeseburger", "dumplings",
             "mango lassi", "falafel wrap", "brownie", "extra rice", "chicken sandwich", "pho"],
    "item2": ["veggie burger", "margherita", "green curry", "nuggets", "beef tacos", "ramen", "caesar salad",
              "poke bowl", "lamb biryani", "orange chicken"],
    "rest": ["Bombay Spice", "Luigi's", "the Thai place on 5th", "Golden Dragon", "Pho 88", "Sakura Sushi",
             "Burger Barn", "Taco Loco", "Mama's Kitchen", "the Greek spot by the station", "Wok Express",
             "Pizza Napoli", "Seoul Bowl", "Green Leaf Cafe"],
    "code": ["WELCOME50", "FREEDEL", "SAVE20", "FRIDAY15", "LUNCH10", "BITE30", "WEEKEND25", "FIRST3"],
    "days": ["3 days", "a week", "10 days", "two weeks", "5 days", "almost a month", "8 days", "over a week"],
    "time": ["7:40pm", "lunch", "1am", "8pm on a Friday", "noon", "9:15pm", "6:30", "my lunch break"],
    "rider": ["Ahmed", "Carlos", "Jess", "Ravi", "Tomasz", "Maria", "Kwame", "Lena", "Diego", "Sam"],
    "nth": ["third", "fourth", "second", "fifth", "third", "like 6th"],
    "plusfee": ["$9.99", "$9.99/month", "$99 a year", "ten bucks a month"],
    "area": ["downtown", "the suburbs", "my area", "Eastside", "our small town", "campus", "the north end"],
}


def fill(template, ctx):
    def rep(m):
        key = m.group(1)
        if key in ctx:
            return ctx[key]
        return random.choice(SLOTS[key])
    return re.sub(r"\{(\w+)\}", rep, template)


# --------------------------------------------------------------------------
# Core sentence banks: CORES[aspect][sentiment] -> list of sentences
# Each core speaks only to its own aspect.
# --------------------------------------------------------------------------
CORES = {
    "AP": {
        "negative": [
            "App crashes every single time I hit Place Order.",
            "Since the {version} update it freezes on the restaurant page and I have to force close it.",
            "Keeps logging me out and then the verification code never arrives.",
            "The app crashed mid checkout and I had no idea if the order went through or not.",
            "Spinning wheel of death on the cart screen for 5 minutes, then 'something went wrong'.",
            "Can't even open it anymore on my {phone}, white screen then it closes.",
            "Checkout button does nothing. Tapped it like 20 times.",
            "Every time I switch to another app and come back my whole cart is gone.",
            "Version {version} is completely broken, menus won't load at all.",
            "It drains my battery like crazy and the phone gets hot just browsing menus.",
            "Says 'network error' constantly even though everything else on my wifi works fine.",
            "I tried to add a tip after delivery and the app crashed three times in a row.",
            "The app is SO slow. Takes forever to load anything, my old phone handles every other app fine.",
            "Got charged and then the app crashed, order never showed up in my history.",
            "Address keeps resetting to my old apartment no matter how many times I change it.",
            "Login with Google just loops back to the login screen.",
            "Push notifications don't work at all after the last update.",
            "Saved cards disappear every few days and I have to re-enter everything.",
            "The search bar freezes the whole app if you type too fast.",
            "Stuck on 'updating your cart' forever. Uninstalled and reinstalled, same thing.",
            "It randomly empties my basket when I apply a coupon.",
            "Constant pop-ups and then it hangs. Unusable on Android 14.",
            "App updated itself last night and now it won't get past the splash screen.",
            "Half the restaurant photos never load and scrolling is laggy as hell.",
            "Tried to reorder from history and it just crashes. Every time.",
            "The dark mode makes half the text invisible, and it crashes when you switch it off.",
            "Payment screen glitches and shows the wrong total until you restart the app.",
            "The app said my order failed so I ordered again... turns out both went through.",
            "OTP screen just hangs. I've been locked out of my account for {days}.",
            "Every update makes it worse. {version} won't even let me edit my address.",
            "It keeps asking me to update even though I'm on the latest version from the store.",
            "Can't scroll past the first few restaurants without it freezing.",
        ],
        "positive": [
            "App runs really smooth now, no crashes since the {version} update.",
            "Super fast app, loads instantly even on my old phone.",
            "Love that it remembers my usual order and checkout takes like 10 seconds.",
            "Whatever you guys fixed in the last update, the app is way snappier.",
            "Never had a single crash and I order 3-4 times a week.",
            "Works flawlessly on my {phone}.",
            "Finally a delivery app that doesn't lag when you scroll through menus.",
        ],
        "neutral": [
            "Is there a reason the app needs location access 'always' instead of just while using it?",
            "Will there be a tablet version? It's stretched on my iPad.",
            "Does the app work offline at all, like to view past orders?",
            "Please add an option to turn off the autoplay food videos, they use a lot of data.",
            "Any plans for a web version so I can order from my laptop at work?",
            "Updated to {version} this morning, haven't had a chance to order yet.",
        ],
    },
    "DT": {
        "negative": [
            "Order took {mins} when the app said {eta}.",
            "ETA kept moving back. {eta} turned into {mins}.",
            "Waited {mins} for a sandwich from a place 1 mile away.",
            "Food showed up {mins} late, I had already eaten cereal.",
            "Every single order this month has been late, not a little late, like 40+ minutes late.",
            "Ordered at {time}, it showed up {mins} later.",
            "Said arriving in 5 min for half an hour straight.",
            "Delivery is painfully slow lately, used to be 25 min now it's always close to an hour.",
            "The 'priority delivery' I paid extra for still took {mins}.",
            "Late again. Third time this week.",
            "It's a 4 minute drive from the restaurant to my house and it still took {mins}.",
            "My order sat at the restaurant 'ready for pickup' for 35 min before anyone collected it.",
            "Scheduled it for 12:30 for a work lunch, arrived at 1:45. Embarrassing.",
            "Took so long that the restaurant had closed by the time it came, apparently.",
            "They batch your order with like 3 others so you're always the last stop.",
            "Always late. Always.",
            "{mins} for breakfast. It was basically lunch by then.",
            "Promised 30 min, delivered in {mins}, no explanation whatsoever.",
            "The delivery times listed are pure fiction.",
            "Order got reassigned to 4 different drivers and arrived {mins} after I placed it.",
            "Placed my order at {time} and it didn't arrive until after 10.",
            "Delivery estimates are a joke, never once arrived on time.",
            "We ordered for my son's birthday and it was over an hour late, kids were starving.",
            "Took nearly two hours on a Tuesday night. Not even busy.",
            "Rain = 90 minute wait apparently.",
            "It said 'arriving early' and then showed up 40 minutes late lol.",
        ],
        "positive": [
            "Food arrived in {fastmins}, faster than the estimate!",
            "Super quick delivery, always early.",
            "Got my order in {fastmins} on a Friday night which is honestly insane.",
            "Delivery has been consistently fast, usually way before the ETA.",
            "Ordered at {time} and it was at my door {fastmins} later.",
            "Lightning fast. My pizza was still steaming.",
            "Never waited more than half an hour, even when it's raining.",
            "Quickest delivery app in {area} by far.",
            "Arrived 10 minutes before the estimated time, every time so far.",
            "Fast delivery even at 1am which is when I need it most lol.",
            "Delivery is quick and the ETA is actually accurate for once.",
            "Was here in {fastmins}. I barely had time to set the table.",
            "Super fast delivery!",
            "Way faster than the other apps I've tried.",
            "I order lunch at work and it always comes on time, which matters when you only get 45 min.",
            "Fast fast fast.",
            "My go-to when I'm hungry NOW, it always gets here quick.",
            "Ordered groceries and dinner same evening, both came well before the time it said.",
            "Was told {eta}, got it in {fastmins}.",
            "Quick delivery even during the Super Bowl rush.",
            "Delivery was really fast considering the snow.",
            "Really impressed with how fast it came.",
            "Food comes fast, usually 20 minutes or less.",
            "Speedy delivery every time I've used it.",
            "I timed it: {fastmins} from tapping order to food in hand.",
            "The scheduled delivery came right at the time I picked, to the minute.",
            "Delivery time has gotten much better over the last few months.",
            "Quick and reliable.",
        ],
        "neutral": [
            "Can you show a more realistic ETA when it's busy? Even a range would help.",
            "Would be nice to be able to schedule orders more than one day in advance.",
            "Why does the delivery estimate change once you place the order vs the restaurant page?",
        ],
    },
    "OA": {
        "negative": [
            "Missing the {item} AGAIN.",
            "Got someone else's order entirely. Not even close to what I ordered.",
            "Ordered the {item2} and got {item} instead.",
            "Half my order was missing and the receipt in the bag said everything was there.",
            "I put 'no onions, severe allergy' in the notes and it came covered in onions.",
            "The {item} and the {item2} were both missing. Basically paid for a bag.",
            "Every time I order from {rest} something is missing.",
            "Asked for extra sauce, got no sauce at all.",
            "Wrong drinks, wrong sides, right total though of course.",
            "They forgot the main dish. I got two sides and a drink for {amount}.",
            "Ordered vegetarian, got chicken. I'm vegetarian for religious reasons, this is not ok.",
            "Got 6 wings instead of 12.",
            "Special instructions are completely ignored, why even have the box.",
            "My order was swapped with someone else's, and they probably got mine.",
            "Received a medium instead of the large I paid for.",
            "Missing items on 3 of my last 5 orders.",
            "No cutlery even though I ticked the box. Ate noodles with a pen lid.",
            "The {item} I ordered never made it into the bag.",
            "Ordered for 4 people and got food for maybe 2.",
            "Gluten free crust was not gluten free. Spent the night sick.",
        ],
        "positive": [
            "Orders are always correct, even with my annoying custom requests lol.",
            "Everything was exactly as ordered, down to the extra pickles.",
            "Never had a missing item in a year of using it.",
            "They actually read the special instructions! No onions means no onions.",
            "Got everything I ordered, nicely labelled per person.",
        ],
        "neutral": [
            "Could you add a checklist so drivers confirm all bags are picked up? That's usually where things go missing.",
            "Is there a way to mark an item as an allergy rather than just a note?",
            "Can you let us add notes per item instead of one note for the whole order?",
        ],
    },
    "CS": {
        "negative": [
            "Customer service is a bot that just loops the same 3 answers.",
            "Support chat closed my ticket without even replying.",
            "Waited 40 minutes in the help chat just to get a copy paste apology.",
            "Support told me to 'contact the restaurant'. The restaurant told me to contact Swiftbite.",
            "There's no phone number, no email, just a chatbot that doesn't understand anything.",
            "The agent literally disconnected when I asked for a manager.",
            "Reported the issue {days} ago, still no response.",
            "Support offered me a $2 credit for a {amount} order that never arrived. Insulting.",
            "Every time you contact support you get a different person who asks you to explain everything again.",
            "Help center has articles for everything except the actual problem I have.",
            "Agent said they'd escalate and then nothing happened, ever.",
            "Customer service is nonexistent.",
            "Support marked my issue as 'resolved' when it absolutely wasn't.",
            "The chatbot kept asking me to rate the conversation before it had helped with anything.",
            "Their support team just argues with you instead of fixing anything.",
            "I sent photos of the wrong order and support said they 'couldn't verify' it.",
            "Spent an hour going back and forth with support and got nowhere.",
            "Support only responds in canned messages, clearly not reading what you write.",
        ],
        "positive": [
            "Customer support sorted my issue in under 5 minutes, really impressed.",
            "Had a problem once and the support agent was super kind and fixed it straight away.",
            "Support chat is actually helpful, a real person replied within a minute.",
            "Shoutout to the support team, they went above and beyond when my order got lost.",
            "Contacted help about a missing drink and they credited me without any hassle.",
            "Support was quick, polite and didn't make me jump through hoops.",
            "The live chat agent was lovely and gave me a voucher for the trouble.",
            "Best customer service of any delivery app I've used.",
        ],
        "neutral": [
            "Is there a phone number for support or is it only the chat?",
            "Please add a way to reopen a closed support ticket.",
            "What are the support hours? The chat seems to go offline late at night.",
            "Would be helpful if support chat history was saved somewhere in the app.",
        ],
    },
    "RP": {
        "negative": [
            "Still waiting on a refund from {days} ago.",
            "I was charged twice for the same order and only one ever showed up.",
            "Refund was approved but it went to 'Swiftbite credits' instead of my card. I don't want credits.",
            "Charged {amount} for an order that got cancelled by the restaurant. No refund yet.",
            "My card got declined in the app but the bank shows the charge went through.",
            "They refunded the {item} but not the delivery fee or the tip.",
            "Apple Pay option disappeared and now it won't accept my debit card either.",
            "There's a random {small} 'pending' charge every time I open the app.",
            "Partial refund of {small} for a {amount} order that was completely wrong.",
            "Refund request was denied automatically, no human ever looked at it.",
            "They charged my card after I cancelled within 1 minute.",
            "PayPal payment fails every time with 'try again later'.",
            "Got refunded to a card I deleted months ago??",
            "The hold on my card is way more than the order total and takes days to drop off.",
            "Refunds take forever and they make you fight for every cent.",
            "Tip was charged twice. Small amount but still, that's my money.",
            "Cash on delivery option is gone and nobody told us.",
            "Refund says 'processed' but it's been {days} and nothing in my account.",
        ],
        "positive": [
            "Refund was instant when my order got cancelled, back on my card same day.",
            "Got a full refund for a missing item without having to send photos or anything.",
            "Paying with Apple Pay is quick and easy.",
            "Love that I can split the bill with roommates right in the app.",
            "They refunded me straight away when the food arrived spilled.",
        ],
        "neutral": [
            "Can you add Venmo as a payment option?",
            "How long do refunds to a credit card usually take?",
            "Is it possible to pay with a gift card from the store?",
            "Please let us choose between credits and a card refund.",
            "Would love an option to split payment between two cards.",
        ],
    },
    "FQ": {
        "negative": [
            "Food arrived stone cold.",
            "My {item} showed up soggy and lukewarm.",
            "Fries were cold and limp, burger was squashed.",
            "Sushi arrived warm. Not in a good way.",
            "Pizza showed up cold with the cheese all slid to one side.",
            "Everything tasted like it had been sitting under a heat lamp for an hour.",
            "Found a hair in my {item}.",
            "Ice cream arrived as soup.",
            "The noodles had turned into one solid block.",
            "Food was cold and greasy, nothing like eating at the restaurant.",
            "Chicken was undercooked, pink in the middle.",
            "The salad was wilted and the bread was stale.",
        ],
        "positive": [
            "Food always arrives hot and fresh.",
            "The {item} from {rest} arrived piping hot, tasted like I was in the restaurant.",
            "Food quality has been great, everything hot and nothing soggy.",
            "Pizza came hot and crispy, I was shocked honestly.",
            "Everything tasted fresh and was still warm.",
            "Even the fries were still crispy which never happens with delivery.",
            "Great food, came hot.",
            "My {item} came perfect, hot and well packed.",
            "The food from {rest} is amazing through the app, same as dining in.",
            "Hot food, generous portions, no complaints.",
        ],
        "neutral": [
            "Would be cool if restaurants could mark which dishes travel well.",
            "Can you add photos of the actual portion sizes? Hard to tell how much you get.",
        ],
    },
    "RD": {
        "negative": [
            "Driver left my food at the wrong building and marked it delivered.",
            "Rider was rude and threw the bag at my door.",
            "The courier called me 5 times because he couldn't read the address, which was right there in the app.",
            "Driver ate some of my fries. The bag was opened and resealed.",
            "My rider just stopped moving on the map for 25 minutes. Pretty sure he was doing other deliveries.",
            "The driver refused to come up to the 3rd floor even though I'm on crutches and put that in the notes.",
            "Courier didn't ring the bell, left it outside in the rain and drove off.",
            "Driver was on the phone the whole time and handed me someone else's bag.",
            "The rider asked me for extra cash 'for the long distance'.",
            "Driver cancelled after picking up the food. Where did my food go??",
            "Courier left it with a random neighbour without telling me.",
            "Guy was smoking while handing me the food, it stank.",
        ],
        "positive": [
            "{rider} the rider was super friendly and even called to check which entrance to use.",
            "Drivers are always polite and careful with the food.",
            "My courier texted me when he was close and waited at the gate, very professional.",
            "The driver went out of his way to find my apartment in a really confusing complex.",
            "Shoutout to {rider}, delivered in a storm and was still smiling.",
            "Riders are lovely, always follow my drop-off notes.",
            "The courier was respectful and kept distance, left it right where I asked.",
            "Driver was kind enough to bring it up to my door even though I'm on the 5th floor.",
            "Every rider I've had has been polite and on point.",
            "Lovely driver, tipped extra.",
            "My driver {rider} sent a photo of where he left it, super helpful.",
            "Courier noticed my drink had leaked and went back to the restaurant to get a new one!",
        ],
        "neutral": [
            "Please let us message the driver before they pick up the food, not just after.",
            "Can you add a way to tip the driver in cash only?",
            "Would be useful to see the rider's vehicle type, I live on a pedestrian street.",
        ],
    },
    "PF": {
        "negative": [
            "Delivery fee {fee} + service fee + small order fee + tip. A {small} meal ended up costing {amount}.",
            "Menu prices are like 30% higher than in the actual restaurant.",
            "The service fee keeps going up and they don't even say why.",
            "Surge pricing on a Tuesday afternoon? Come on.",
            "Way too expensive now. Used to be a treat, now it's a rip off.",
            "{fee} delivery fee for a restaurant 0.8 miles away is ridiculous.",
            "Hidden fees only show up at the final screen. Shady.",
            "Prices in the app don't match the prices on the receipt in the bag.",
            "A burger and fries for {amount}. No thanks.",
            "The 'small order fee' kicks in under $15 which is literally one meal.",
            "Fees are out of control, I'm going back to picking up myself.",
        ],
        "positive": [
            "Delivery fees are reasonable, way cheaper than the competition.",
            "Prices are the same as in the restaurant, which I really appreciate.",
            "No silly service fees, what you see is what you pay.",
            "Cheap delivery and no surprise charges at checkout.",
        ],
        "neutral": [
            "Can you show the full price including fees on the restaurant page, before checkout?",
            "Why is the service fee different on different orders?",
            "Is the delivery fee based on distance or the restaurant?",
            "Would be good to see a breakdown of what part of the fee goes to the driver.",
            "Is there a student discount on fees?",
        ],
    },
    "PR": {
        "negative": [
            "Promo code {code} says 'invalid' even though I got it in your own email.",
            "The coupon got removed from my order after I paid, so I paid full price.",
            "'50% off' turned out to be 50% off up to $3. Misleading.",
            "Referral credit never showed up even though my friend placed his first order.",
            "My loyalty points just vanished overnight.",
            "The deals are only for restaurants nobody wants to order from.",
            "Code {code} worked for my friend but says I'm 'not eligible'. No reason given.",
            "Free delivery promo applied but then they added a 'service adjustment' fee. Lol.",
            "I keep getting promo notifications for deals that are expired when I tap them.",
        ],
        "positive": [
            "The weekly deals are great, I got 40% off at {rest} last night.",
            "{code} worked perfectly, saved me a lot on my first order.",
            "Love the loyalty stamps, got a free meal after 10 orders.",
            "Lots of good discounts, I barely ever pay full price.",
            "The referral credit came through instantly, nice.",
            "BOGO deals on Tuesdays are a lifesaver for a broke student.",
            "Great promos. Got free delivery for my whole first month.",
            "The rewards actually add up, I've had 3 free lunches this year.",
        ],
        "neutral": [
            "Can promo codes be combined with Plus discounts?",
            "Where do I enter a referral code if I skipped it at signup?",
            "Do loyalty points expire?",
            "Can you show when a promo code expires before I try to use it?",
            "Would love a student deal section.",
        ],
    },
    "TR": {
        "negative": [
            "The tracking map is useless, the driver icon teleports around and the ETA is always wrong.",
            "Order status said 'preparing' for an hour, then suddenly 'delivered'. I never got it.",
            "Tracking stopped updating as soon as the rider picked it up.",
            "Map showed my driver going the complete opposite direction for 15 minutes.",
            "Got the 'your food is here!' notification when the driver was still 20 minutes away.",
            "No live tracking at all, just 'on the way' with no map.",
            "Status updates come all at once at the end, so pointless.",
        ],
        "positive": [
            "Live tracking is spot on, I can see exactly where my driver is.",
            "Love the tracking map, it's really accurate.",
            "The status updates are clear and I always know exactly when to go downstairs.",
            "Tracking is super precise, the notification came right as he pulled up.",
            "I like that you can watch the restaurant prepare it step by step.",
            "Real time tracking works great.",
            "The ETA countdown is accurate to the minute.",
        ],
        "neutral": [
            "Could you add a widget for the lock screen to track the order?",
            "Can you share live tracking with someone else? Ordering for my mom.",
            "Is it possible to get a text instead of a push notification when the driver is close?",
        ],
    },
    "UI": {
        "negative": [
            "The new layout is confusing, I can't find my past orders anymore.",
            "Search is terrible. I type 'pizza' and get a nail salon and a pharmacy.",
            "Too many ads and 'sponsored' restaurants, I have to scroll forever to find what I want.",
            "Filters reset every time you go back. Infuriating.",
            "Font is tiny and there's no way to make it bigger.",
            "Why does it take 6 taps to change the delivery address?",
        ],
        "positive": [
            "Really easy to use, my grandma figured it out in a minute.",
            "Clean design, everything is where you expect it to be.",
            "Super intuitive app, ordering is quick and simple.",
            "The reorder button is genius.",
            "Love how easy it is to filter by cuisine and dietary stuff.",
            "Simple to use and looks great.",
            "The app is easy and straightforward, no clutter.",
            "Easy to navigate.",
            "The search actually works, I can find dishes not just restaurants.",
            "Love the new design, very clean.",
            "So easy. Three taps and dinner's on the way.",
            "Group ordering is so easy, everyone adds their own stuff.",
            "Menus have photos for everything which makes deciding easy.",
            "Saving favourite restaurants is handy.",
            "User friendly, even for someone like me who hates apps.",
            "Ordering is effortless.",
            "Love that it shows calories and allergens right on the menu.",
            "Nice simple checkout.",
            "Dark mode looks great.",
            "Easy to use app.",
            "Everything is laid out nicely.",
            "Very easy to customise orders.",
        ],
        "neutral": [
            "Please add a dark mode.",
            "Can you add a 'hide this restaurant' option?",
            "Would be great to sort by distance not just by 'recommended'.",
            "Please bring back the old order history layout, it was easier to read.",
            "Any chance of adding a dietary filter for halal?",
            "Feature request: let me save multiple addresses with nicknames (home, work, gym).",
            "Can you make the menu text bigger? Accessibility setting maybe?",
            "Suggestion: show which restaurants are about to close soon.",
            "Could you add a favourites tab on the home screen?",
        ],
    },
    "RS": {
        "negative": [
            "Barely any restaurants in {area}, it's the same 6 fast food places.",
            "Half the restaurants listed are always 'currently unavailable'.",
            "My favourite places dropped off the app last month.",
        ],
        "positive": [
            "Huge selection of restaurants, way more than the other apps here.",
            "Great variety, from cheap eats to proper sit-down places.",
            "Love that they have small local places, not just chains.",
            "So many options in {area}, I'm spoiled for choice.",
            "Found an amazing Ethiopian place through the app that I never knew existed.",
            "Great selection of vegan restaurants.",
            "They've added loads of new restaurants recently.",
            "Even late at night there are plenty of places open.",
            "Lots of choice, something for everyone in the family.",
            "Good mix of cuisines.",
            "Every restaurant I like is on here.",
            "They even have the tiny dumpling shop near my office!",
        ],
        "neutral": [
            "Any plans to expand to {area}? Only a handful of restaurants deliver here.",
            "Can you add grocery stores too?",
            "Please add more breakfast places, almost nothing is open before 10.",
            "Will {rest} be coming back to the app?",
            "Are there plans to add pharmacy delivery?",
            "Would love to see more halal options listed.",
        ],
    },
    "PK": {
        "negative": [
            "Soup leaked all over the bag, half of it was gone.",
            "Drinks weren't sealed and spilled everywhere.",
            "Curry container wasn't closed properly, the whole bag was soaked.",
            "Way too much plastic. Three bags for one meal.",
            "Bag wasn't sealed at all, anyone could've opened it.",
        ],
        "positive": [
            "Packaging is great, tamper-proof seal on every bag.",
            "Everything came neatly packed, no spills even with soup.",
            "Love the eco friendly packaging.",
        ],
        "neutral": [
            "Can you add a 'no plastic cutlery' default setting?",
            "Would be good if restaurants had to use sealed bags.",
            "Is there a way to request less packaging?",
        ],
    },
    "SB": {
        "negative": [
            "Plus membership is a scam, 'free delivery' but they jack up the service fee instead.",
            "Tried to cancel Plus and the button just takes you in circles.",
            "Charged {plusfee} for Plus after the free trial with zero reminder.",
            "Paying for Plus and I still get charged delivery on half the restaurants.",
            "Cancelled Plus {days} ago and they charged me again this month.",
        ],
        "positive": [
            "Swiftbite Plus pays for itself after 2 orders a month.",
            "Plus is totally worth it, free delivery on almost everything.",
            "Love my Plus membership, the member-only deals are great.",
            "Plus at {plusfee} is a no brainer if you order a lot.",
        ],
        "neutral": [
            "Is there a family plan for Plus?",
            "Does Plus free delivery apply to grocery orders?",
            "Can I pause my Plus membership while I'm travelling?",
            "Is there a student price for Plus?",
        ],
    },
}

# Extra neutral cores (questions / suggestions / plain statements)
CORES["UI"]["neutral"] += [
    "Can you add a reorder button on the home screen instead of hiding it in the account tab?",
    "Would be nice to have a 'surprise me' button for indecisive people like me lol.",
    "Is there a way to change the app language? It's stuck on my phone's default.",
    "Please let us sort menus by price.",
    "Could you add Spanish? My parents use it too.",
]
CORES["AP"]["neutral"] += [
    "Does the app support Android Auto? Would be handy for pickup orders.",
    "Why does the app need access to my contacts?",
    "Is the {version} update the one with the new home screen? Mine still looks the same.",
]
CORES["RS"]["neutral"] += [
    "Can you show restaurant opening hours on the listing page?",
    "Is there a way to request a restaurant be added?",
]
CORES["PR"]["neutral"] += [
    "Do promo codes work on pickup orders or only delivery?",
    "How do I see my loyalty points balance? Can't find it anywhere.",
]
CORES["PF"]["neutral"] += [
    "Is the service fee the same for pickup orders?",
    "Do you charge extra for ordering from two restaurants at once?",
]
CORES["TR"]["neutral"] += [
    "Can the tracking show which order number I am in the driver's route?",
    "Would be nice to get a notification when the restaurant accepts the order.",
]
CORES["RP"]["neutral"] += [
    "Does the app accept SNAP/EBT for grocery orders?",
    "Can I get a proper itemised receipt with tax for work expenses? The email one doesn't have a company name field.",
]
CORES["CS"]["neutral"] += [
    "Is there a support email for business accounts?",
    "How do I report a problem with an order from last week? The help button only shows recent ones.",
]
CORES["DT"]["neutral"] += [
    "Does choosing 'standard' instead of 'priority' actually make a big difference in time?",
    "What does 'batched delivery' mean on the checkout screen?",
]
CORES["OA"]["neutral"] += ["Can you show a photo of the packed order before the driver leaves the restaurant?"]
CORES["RD"]["neutral"] += ["Is there a way to request the same driver again?"]
CORES["SB"]["neutral"] += ["Does Plus include free delivery from every restaurant or just some?"]
CORES["PK"]["neutral"] += ["Can restaurants label which bag has which person's food? We order for the office."]
CORES["FQ"]["neutral"] += ["Do restaurants on the app get inspected? Just curious how that works."]

# Aspect-specific elaborations: same aspect, same sentiment; appended after a core
DETAILS = {
    ("AP", "negative"): ["Already tried reinstalling and clearing the cache.", "I'm on a {phone}, fully updated.",
                         "Restarted my phone twice, same thing.",
                         "My partner's phone does the exact same thing so it's not just me.",
                         "Happens on wifi and on mobile data.", "Ended up ordering through the website instead.",
                         "Had to call the restaurant directly in the end.", "Sent a bug report, heard nothing.",
                         "This started right after the latest update.", "Was fine until about two weeks ago."],
    ("AP", "positive"): ["Not a single glitch in months.", "Even on my {phone} it's smooth."],
    ("DT", "negative"): ["By then the food was obviously not hot anymore.",
                         "Watched the ETA jump from 7:50 to 8:35 to 'soon'.",
                         "The restaurant is literally 10 minutes away.", "I could've walked there and back twice.",
                         "No notification, no apology, nothing.", "Gave up and made toast while waiting.",
                         "My lunch break was over before it showed up.", "Not even a busy time of day."],
    ("DT", "positive"): ["Even beat the estimate by a good 10 minutes.", "On a rainy Friday night too!",
                         "Way faster than calling the restaurant directly.", "And that was during dinner rush.",
                         "Honestly didn't expect it so soon."],
    ("OA", "negative"): ["The receipt stapled to the bag listed it as included.", "This is from {rest}, not the first time.",
                         "Had to send photos to prove it.", "Kids ended up sharing one meal.", "Paid {amount} for this.",
                         "Checked the bag twice."],
    ("OA", "positive"): ["Even the extra sauces were there.", "Not once had to contact support about it."],
    ("CS", "negative"): ["Spent 45 minutes in that chat.", "Ticket number and everything, still nothing.",
                         "The agent kept asking for my order number which I'd already given twice.",
                         "Got a survey about my 'great experience' afterwards lol.", "Felt like talking to a wall."],
    ("CS", "positive"): ["Took less than 5 minutes start to finish.",
                         "No bot, a real person who actually read my message."],
    ("RP", "negative"): ["Bank says nothing pending from them.", "That's {amount} I'm just out.",
                         "Had to dispute it with my bank in the end.",
                         "Support keeps saying 5-7 business days. It's been longer.", "Screenshots attached to the ticket, nothing."],
    ("RP", "positive"): ["Money was back on my card the same afternoon."],
    ("FQ", "negative"): ["Had to microwave everything.", "Basically inedible.", "Went straight in the bin.",
                         "Never had that problem eating at the restaurant itself."],
    ("FQ", "positive"): ["Tasted like it came straight out of the kitchen.", "Portions were generous too."],
    ("RD", "negative"): ["Left a note with clear instructions, totally ignored.", "Reported it, no reply.",
                         "The photo proof was of someone else's door."],
    ("RD", "positive"): ["Gave a bigger tip than usual.", "Always a smile even at midnight."],
    ("PF", "negative"): ["The same order from the restaurant's own website is {small} cheaper.",
                         "Checked the receipt, the menu prices are inflated too.", "Adds up fast for a family of four."],
    ("PF", "positive"): ["Ends up cheaper than driving there myself."],
    ("PR", "negative"): ["Spent 20 minutes trying to get it to apply.", "Felt like bait and switch."],
    ("PR", "positive"): ["Basically paid half price.", "Used it on a big family order too."],
    ("UI", "positive"): ["Took me less than a minute to place my first order.",
                         "My dad who barely uses a smartphone manages fine."],
    ("UI", "negative"): ["Took me 10 minutes to find the reorder button."],
    ("TR", "negative"): ["Ended up just standing by the window guessing."],
    ("TR", "positive"): ["I knew exactly when to head downstairs."],
    ("RS", "positive"): ["Tried 4 new places this month alone."],
}

STANDALONE_LONG = [
    ("Ok so I've been using Swiftbite for about 3 years and I've defended it to friends who said it was bad. Not anymore. Last Saturday I ordered dinner for my family of five, {amount}, from {rest}. The app said 35 minutes. An hour later the tracking showed the driver hadn't even picked it up. Then it said delivered. Nothing at my door. Support chat took 25 minutes to connect, and the agent offered me a 20% voucher. I didn't want a voucher, I wanted the food or my money. After two more chats I got a partial refund. My kids ate cereal for dinner. Done.", [("DT", "negative"), ("TR", "negative"), ("CS", "negative")], "negative"),
    ("I want to give a proper review because I see so many angry ones here. I order probably 4 times a week, mostly lunch at the office and dinner on weekends. Delivery is usually within 25 minutes, the drivers in my area are friendly and follow instructions, and when something has been missing (twice in a year) support refunded it without fuss. Is it a bit pricey? Sure, but you're paying for convenience. The app has never crashed on me. Honestly can't ask for much more from a delivery app.", [("DT", "positive"), ("RD", "positive"), ("CS", "positive")], "positive"),
    ("Long review sorry. The good: huge restaurant selection, way more than the other apps in our city, and the app is easy to use, my 70 year old mum orders on it by herself. The bad: fees. A {small} kebab ended up costing almost {amount} after the delivery fee, service fee, small order fee and a 'busy area' fee. I get that drivers need to be paid but where does all that money go? I still use it because of the choice, but I only order when I really can't be bothered to cook now.", [("RS", "positive"), ("UI", "positive"), ("PF", "negative")], "mixed"),
    ("Writing this from my desk at 2:47pm where I am still waiting for the lunch I ordered at 12:15. The restaurant says it was ready at 12:40. The app has assigned and unassigned three different drivers. The ETA now says 'calculating'. I've contacted support twice and both times got a message saying they're 'experiencing high volumes'. I'm not even mad anymore, I'm just impressed at this point. Actually no, I'm mad. Cancel button is greyed out too so I can't even get my money back.", [("DT", "negative"), ("CS", "negative"), ("AP", "negative")], "negative"),
]

# --------------------------------------------------------------------------
# Aspect-free framing
# --------------------------------------------------------------------------
OPENERS = {
    "negative": ["Worst experience ever.", "Honestly so disappointed.", "Ugh.", "Wow.", "Do not download.",
                 "Absolute joke of an app.", "Not happy at all.", "Used to love this app.",
                 "I really wanted to like this.", "Seriously?", "Where do I even start.",
                 "Long time user here, but I'm done.", "Terrible.", "Getting worse every month.",
                 "1 star because I can't give zero.", "Frustrating.", "This is getting ridiculous.",
                 "What happened to this app?", "Avoid.", "Never again.", "Very poor.",
                 "Ordered dinner last night.", "Tried this for the first time today.", "So annoyed right now."],
    "positive": ["Love this app!", "Great app.", "Amazing!", "Honestly the best.", "5 stars.",
                 "Been using it for 2 years now.", "Can't complain.", "Really impressed.", "Excellent!",
                 "My new favourite app.", "Just wow.", "Switched from another app and so glad I did.",
                 "Very happy customer here.", "Brilliant.", "Highly recommend!", "Love love love.",
                 "So good.", "First time using it today.", "Perfect.", "Solid app."],
    "mixed": ["Mixed feelings.", "It's ok.", "Good and bad.", "Decent but not great.",
              "Some good, some bad.", "Love/hate relationship with this app.", "Hit and miss.",
              "3 stars, here's why.", "Not bad, not great."],
    "neutral": ["Quick question.", "Just wondering,", "A question for the devs:", "Hi team,", "Hey,", "Hello,"],
    "neutral_req": ["Suggestion:", "Feature request.", "Small request.", "Hi team,", "Hey,", "Hello,"],
}
CONTEXTS = {
    "negative": ["This is the {nth} time this month.", "I've been a customer since 2021.", "I order almost daily.",
                 "My kids were waiting the whole time.", "I was on my lunch break.", "It was my birthday dinner.",
                 "I've spent hundreds of dollars on this app.", "Not the first time either.",
                 "I'm pregnant and was really looking forward to this.", "Had friends over too.",
                 "I was working a double shift and just wanted food.", "This was a {amount} order btw."],
    "positive": ["I order like 3 times a week.", "Used it for a family dinner tonight.",
                 "Ordered after a long shift.", "Been a customer for over a year.", "Tried it for the first time.",
                 "Ordered for a team lunch at work.", "Used it during finals week, lifesaver."],
    "mixed": ["I use it a few times a month.", "Been using it about a year.", "Ordered maybe 15 times so far."],
    "neutral": ["I use the app weekly.", "Just started using the app.", "Not urgent, just an idea.",
                "Couldn't find the answer in the FAQ.", "Saw this in another app and it was handy.",
                "Asking for my whole office.", "Would make my life a lot easier.", "Been wondering this for a while."],
}
CLOSERS = {
    "negative": ["Uninstalling.", "Deleting the app.", "Fix this please.", "Never again.", "Do better.",
                 "Going back to the other app.", "Waste of money.", "Ridiculous.", "Avoid.",
                 "Absolutely unacceptable.", "Not ordering again.", "Pathetic.", "Sort it out.",
                 "What a joke.", "Back to cooking I guess.", "Last time I use this.", "Seriously disappointed.",
                 "Done with this app.", "Shame, it used to be good."],
    "positive": ["Highly recommend!", "Keep it up!", "Will order again.", "10/10.", "Thank you!",
                 "Couldn't be happier.", "Best delivery app around.", "Great job guys.",
                 "Recommended to all my friends.", "Love it.", "Five stars from me.", "Never going back to cooking."],
    "mixed": ["Would be 5 stars if they fix this.", "Hope they sort it out.", "Could be great with a few fixes.",
              "3 stars for now.", "Still using it, for now.", "Fix that and I'll update my review."],
    "neutral": ["Thanks.", "Thanks!", "Cheers.", "Thank you.", "Appreciate it.", "Thanks in advance."],
}
SAME_CONNECT = ["", "", "Also ", "Plus ", "And ", "On top of that, ", "Oh and ", "Also, ", "And then "]
CONTRAST = {"to_neg": ["But ", "But ", "However, ", "That said, ", "", "Only thing is, ", "Downside: "],
            "to_pos": ["But ", "That said, ", "", "On the plus side, ", "To be fair, ", "However, "]}

EMOJI = {
    "positive": ["😍", "👍", "🙌", "❤️", "🔥", "😊", "⭐⭐⭐⭐⭐", "💯", "😋", "👌"],
    "negative": ["😡", "🤬", "👎", "😤", "🙄", "😒", "😭", "🤦‍♂️", "💀", "😠"],
    "mixed": ["🤷", "😐", "🤷‍♀️"],
    "neutral": ["🙏", "🤔", "🙂"],
}

# --------------------------------------------------------------------------
# Fully hand-written reviews (text, [(aspect, sentiment)], overall)
# --------------------------------------------------------------------------
STANDALONE = [
    ("Oh great, another update that 'improves performance'. Now it crashes before I can even see the menu. Amazing work guys.", [("AP", "negative")], "negative"),
    ("Love paying {fee} in delivery fees for a cold burger. 10/10 would starve again.", [("PF", "negative"), ("FQ", "negative")], "negative"),
    ("Wow, only 90 minutes for a pizza from 2 streets away. Truly the future of food.", [("DT", "negative")], "negative"),
    ("Thanks for the $1 credit after losing my entire dinner, really feel valued as a customer 🙄", [("CS", "negative")], "negative"),
    ("Nothing says premium service like your Plus membership still charging me delivery fees. Bravo.", [("SB", "negative")], "negative"),
    ("Fantastic tracking feature, I got to watch my driver tour the entire city with my food.", [("TR", "negative"), ("RD", "negative")], "negative"),
    ("Really appreciate how the app logs me out every time I'm starving. Builds character.", [("AP", "negative")], "negative"),
    ("Great, the chatbot told me to 'try turning it off and on again' about a missing order. Genius.", [("CS", "negative")], "negative"),
    ("Best diet app ever, half my food never arrives.", [("OA", "negative")], "negative"),
    ("ordered thai at 8, got it at 9:40, it was cold, rice was missing, driver didnt even say anything just dropped it and left, contacted support and they gave me 15% off my NEXT order like I want to do this again lmao", [("DT", "negative"), ("OA", "negative"), ("CS", "negative")], "negative"),
    ("I don't usually write reviews but I have to say this app has gotten so much worse. Two years ago it was fast, the riders were great and support actually answered. Now everything takes an hour, the fees have tripled and every time something goes wrong you're stuck talking to a bot that can't understand a simple sentence. I've moved to the competitor and honestly I'm not looking back.", [("DT", "negative"), ("PF", "negative"), ("CS", "negative")], "negative"),
    ("total trash app", [("AP", "negative")], "negative"),
    ("App wont open", [("AP", "negative")], "negative"),
    ("crashes constantly smh", [("AP", "negative")], "negative"),
    ("wheres my refund", [("RP", "negative")], "negative"),
    ("Never on time!!!", [("DT", "negative")], "negative"),
    ("fees fees fees", [("PF", "negative")], "negative"),
    ("Cold food, every time.", [("FQ", "negative")], "negative"),
    ("Missing items again 🙄", [("OA", "negative")], "negative"),
    ("My order (#58213) was marked delivered at 8:12pm. I was standing at my front door at 8:12pm. There was no driver. The photo they sent is of a door that is not my door, it's not even my street. Support said they can't refund because 'the delivery was confirmed'. Confirmed by who??", [("RD", "negative"), ("CS", "negative")], "negative"),
    ("I'm a single mom and I budget carefully. The app showed {amount} at checkout and my bank got charged $12 more than that. Nobody can explain the difference.", [("RP", "negative")], "negative"),
    ("They removed the option to leave the food at the door without a phone call. I work nights and sleep during the day, the driver calling wakes me up every single time.", [("UI", "negative")], "negative"),
    ("Whoever designed the new home screen clearly never orders food. I have to scroll past 15 'featured' places I don't care about to find my favorites.", [("UI", "negative")], "negative"),
    ("Restaurant cancelled my order after 45 minutes of 'preparing'. App didn't notify me, I just found out when I checked.", [("TR", "negative"), ("DT", "negative")], "negative"),
    ("i literally just want to change my phone number in the account and theres no way to do it???", [("UI", "negative")], "negative"),
    ("The driver was lovely, not his fault. But the restaurant took 50 min to make the food and it was cold by the time it got here.", [("RD", "positive"), ("DT", "negative"), ("FQ", "negative")], "mixed"),
    ("Food is good and delivery is usually fast, but the app crashes way too often on iOS 18. Had to reinstall twice this month.", [("DT", "positive"), ("AP", "negative")], "mixed"),
    ("Cheap fees compared to others, great. Support though is nonexistent when something goes wrong.", [("PF", "positive"), ("CS", "negative")], "mixed"),
    ("Delivery is fast but they get my order wrong like half the time. Pick one I guess", [("DT", "positive"), ("OA", "negative")], "mixed"),
    ("Great selection of restaurants. Shame the delivery fees make most of them not worth it.", [("RS", "positive"), ("PF", "negative")], "mixed"),
    ("The app itself is lovely to use, really clean. But my last 3 orders were late by 30+ minutes.", [("UI", "positive"), ("DT", "negative")], "mixed"),
    ("Riders are always nice. Tracking map is a disaster though, never shows where they actually are.", [("RD", "positive"), ("TR", "negative")], "mixed"),
    ("Support refunded me quickly which I appreciate, but I shouldn't have to contact them every other order because something is missing.", [("CS", "positive"), ("OA", "negative")], "mixed"),
    ("Plus is good value for me. The constant notifications trying to sell me stuff are not.", [("SB", "positive"), ("UI", "negative")], "mixed"),
    ("Promo codes are generous, I'll give them that. Food often arrives lukewarm though.", [("PR", "positive"), ("FQ", "negative")], "mixed"),
    ("Absolutely love this app. Fast, easy and the drivers are always so nice. Ordered from {rest} last night and it was here in 20 min, still hot!", [("DT", "positive"), ("RD", "positive"), ("FQ", "positive")], "positive"),
    ("best app ever", [("UI", "positive")], "positive"),
    ("fast and easy", [("DT", "positive"), ("UI", "positive")], "positive"),
    ("Quick delivery 👍", [("DT", "positive")], "positive"),
    ("Never had an issue in 2 years. Food comes fast, app works, what more do you want.", [("DT", "positive"), ("AP", "positive")], "positive"),
    ("Had a mixup with my order (wrong curry) and support refunded it within 2 minutes and gave me a voucher. That's how you keep customers.", [("CS", "positive"), ("RP", "positive")], "positive"),
    ("As someone with a nut allergy I really appreciate that the allergen info is on every item and the restaurants actually respect the notes. Haven't had a single issue.", [("UI", "positive"), ("OA", "positive")], "positive"),
    ("This app saved me during my move. No kitchen for a week and I ate great every night. Huge variety, quick, cheap enough.", [("RS", "positive"), ("DT", "positive")], "positive"),
    ("I'm a nurse on nights and this is the only app that delivers to the hospital at 3am reliably. The riders know the building now lol. Thank you guys.", [("DT", "positive"), ("RD", "positive")], "positive"),
    ("Honestly I was skeptical about Plus but it's paid for itself, free delivery and extra deals every week.", [("SB", "positive"), ("PR", "positive")], "positive"),
    ("The group order feature made our office lunch so easy, 14 people ordered from 3 different places and it all came together.", [("UI", "positive")], "positive"),
    ("gr8 app luv it", [("UI", "positive")], "positive"),
    ("Delivery driver Kwame deserves a raise. Pouring rain, he walked my order up 6 flights because the lift was broken.", [("RD", "positive")], "positive"),
    ("Got a free dessert with my order because it was my birthday, cute touch!", [("PR", "positive")], "positive"),
    ("Ordered at 11:58pm expecting nothing to be open and still had 30+ options. Love it.", [("RS", "positive")], "positive"),
    ("Is it possible to add a tip after the delivery instead of before? Sometimes I want to tip more if the driver was great.", [("RD", "neutral")], "neutral"),
    ("When will Apple Watch support be available?", [("AP", "neutral")], "neutral"),
    ("Can you add a 'leave at door' option with photo confirmation?", [("RD", "neutral")], "neutral"),
    ("I order mostly for my elderly father who lives across town. Would be great to have a 'send as gift' option with his address and number.", [("UI", "neutral")], "neutral"),
    ("How do I delete my account and all my data? Couldn't find it in settings.", [("UI", "neutral")], "neutral"),
    ("Does the app deliver to university dorms? The address field won't accept room numbers.", [("UI", "neutral")], "neutral"),
    ("Is there a minimum order amount for free delivery with Plus?", [("SB", "neutral")], "neutral"),
    ("Can restaurants show estimated prep time separately from delivery time?", [("DT", "neutral")], "neutral"),
    ("Please consider adding a donation round-up option at checkout for local food banks.", [("UI", "neutral")], "neutral"),
    ("Would love a calorie counter integration with health apps.", [("UI", "neutral")], "neutral"),
    ("I switched phones and my order history is gone. Is there a way to restore it?", [("AP", "neutral")], "neutral"),
    ("Not sure if this is the place to ask but how do I become a driver?", [("RD", "neutral")], "neutral"),
    ("Delivery was fine. Food was fine. Nothing special either way.", [("DT", "neutral"), ("FQ", "neutral")], "neutral"),
    ("Ordered twice so far. Both times arrived roughly when it said.", [("DT", "neutral")], "neutral"),
    ("It does what it says. Prices about the same as the other apps.", [("PF", "neutral")], "neutral"),
    ("my food came in 20 min!!!!! but the app made me log in 3 times first lol", [("DT", "positive"), ("AP", "negative")], "mixed"),
    ("5 stars for the driver, 1 star for the restaurant. averaging it out", [("RD", "positive"), ("FQ", "negative")], "mixed"),
    ("Order arrived quick and hot but they charged me a {fee} 'service fee' that wasn't shown until the last screen. Not cool.", [("DT", "positive"), ("FQ", "positive"), ("PF", "negative")], "mixed"),
    ("The new update fixed the crashing finally!! Took long enough though, I was about to switch.", [("AP", "positive")], "positive"),
    ("Driver couldn't find my house so I had to walk to the end of the street in my pajamas. In January. In the snow.", [("RD", "negative")], "negative"),
    ("Ordered a 'large' fries and got what can only be described as a fry sample.", [("FQ", "negative")], "negative"),
    ("I have been charged a cancellation fee for an order the RESTAURANT cancelled. Explain that to me.", [("RP", "negative")], "negative"),
    ("The 'customer happiness team' is the least happy-making experience I've had all year.", [("CS", "negative")], "negative"),
    ("Delivery was supposed to be contactless. Driver knocked, rang, called, and then asked me to sign something on his phone.", [("RD", "negative")], "negative"),
    ("Version {version} broke the address autocomplete. It now puts me in a different city lol", [("AP", "negative")], "negative"),
    ("they keep sending me notifications at 2am about deals. stop", [("PR", "negative")], "negative"),
    ("Tracking said my driver was at my door. He was not at my door. He was at a gas station 3 miles away.", [("TR", "negative")], "negative"),
    ("Was skeptical after reading the reviews here but honestly 6 orders in and zero problems. Quick, accurate, friendly drivers.", [("DT", "positive"), ("OA", "positive"), ("RD", "positive")], "positive"),
    ("Simple, quick, never lets me down. Use it every Friday for pizza night with the kids.", [("UI", "positive"), ("DT", "positive")], "positive"),
    ("Lots of local places I didn't know about. The Lebanese spot I found here is now my favourite restaurant.", [("RS", "positive")], "positive"),
    ("Got my food. It was food. Driver was a driver. 3 stars.", [("FQ", "neutral"), ("RD", "neutral")], "neutral"),
    ("Kinda wish there was a way to see the restaurant's hygiene rating in the app.", [("RS", "neutral")], "neutral"),
    ("Drivers are great, food is great, but WHY does the app need to show me a full screen ad every time I open it", [("RD", "positive"), ("FQ", "positive"), ("UI", "negative")], "mixed"),
    ("Order was perfect, nothing missing, super hot. Tracking map froze halfway though so I had no clue when it would arrive.", [("OA", "positive"), ("FQ", "positive"), ("TR", "negative")], "mixed"),
    ("Refunds are quick at least. Which is good because I need them a lot.", [("RP", "positive"), ("OA", "negative")], "mixed"),
    ("i ordered a pizza and they gave me a pizza. fast too. what more do u want", [("OA", "positive"), ("DT", "positive")], "positive"),
    ("Can't log in since yesterday. Reset password 4 times. Email never arrives. Support chat requires you to be logged in. Genius.", [("AP", "negative"), ("CS", "negative")], "negative"),
    ("Paid for 'express delivery'. It was not express. It was not even regular. It was glacial.", [("DT", "negative")], "negative"),
    ("Driver called to say the restaurant was closed, which the app should've known before letting me order.", [("RS", "negative")], "negative"),
    ("The burger was fine but they put the milkshake on its side in the bag so everything was covered in strawberry", [("PK", "negative")], "negative"),
    ("Sealed bags with a sticker now, love that. No more wondering if the driver snacked on my fries.", [("PK", "positive")], "positive"),
]

# --------------------------------------------------------------------------
# Row-level metadata
# --------------------------------------------------------------------------
FIRST = ["Priya", "Mike", "Jen", "Ahmad", "Chloe", "Tunde", "Sofia", "Brandon", "Mei", "Luis", "Hannah", "Omar",
         "Kayla", "Raj", "Emily", "Marcus", "Nadia", "Tyler", "Grace", "Dmitri", "Aisha", "Jordan", "Fatima",
         "Kevin", "Olivia", "Sanjay", "Rachel", "Andre", "Bethany", "Hiro", "Zoe", "Carlos", "Imani", "Pete",
         "Laura", "Yusuf", "Megan", "Ben", "Ana", "Derek"]
LAST_INIT = list("ABCDEFGHIJKLMNOPRSTVWY")
HANDLES = ["foodie_mike", "hungryhippo22", "jenna.b", "xXgamerXx", "the_real_dave", "pizzalover99", "kmart1987",
           "sleepy_panda", "noodle_queen", "ravs", "j.ortiz", "tired_mom_of_3", "nightowl", "burrito_bandit",
           "tom_k", "lilyp", "dev_guy", "sunnydays", "macncheese", "SaraJ", "chef_wannabe", "user8841",
           "coffee_addict", "bigal", "mr_t", "ashxo", "nomnom", "deliverydude", "kiki", "zk"]
PHONES = {"Google Play": ["Pixel 7", "Galaxy S22", "Redmi Note 12", "OnePlus 9", "Galaxy A54", "Pixel 8"],
          "App Store": ["iPhone 13", "iPhone 15 Pro", "iPhone 11", "iPhone SE", "iPhone 14", "iPhone 12 mini"]}

TITLES = {
    ("AP", "negative"): ["Keeps crashing", "Broken after update", "Can't log in", "Unusable", "Fix the app!", "Crashes at checkout", "So buggy"],
    ("AP", "positive"): ["Smooth app", "Runs great", "No more crashes"],
    ("DT", "negative"): ["Always late", "Slow delivery", "Took forever", "ETA is a lie", "Late again"],
    ("DT", "positive"): ["Super fast!", "Quick delivery", "Fast and reliable", "So quick"],
    ("OA", "negative"): ["Missing items", "Wrong order", "Got someone else's food", "Incomplete order"],
    ("OA", "positive"): ["Always accurate", "Orders correct"],
    ("CS", "negative"): ["Useless support", "No customer service", "Support is a bot"],
    ("CS", "positive"): ["Great support", "Helpful customer service"],
    ("RP", "negative"): ["Where is my refund", "Charged twice", "No refund", "Payment issues"],
    ("RP", "positive"): ["Quick refund"],
    ("FQ", "negative"): ["Cold food", "Food arrived cold", "Soggy and cold"],
    ("FQ", "positive"): ["Hot and fresh", "Great food"],
    ("RD", "negative"): ["Rude driver", "Driver issues", "Wrong address delivery"],
    ("RD", "positive"): ["Lovely drivers", "Great courier"],
    ("PF", "negative"): ["Too expensive", "Hidden fees", "Rip off"],
    ("PF", "positive"): ["Fair prices"],
    ("PR", "negative"): ["Promo doesn't work", "Misleading deals"],
    ("PR", "positive"): ["Great deals", "Love the discounts"],
    ("TR", "negative"): ["Tracking is useless", "Wrong tracking"],
    ("TR", "positive"): ["Accurate tracking"],
    ("UI", "negative"): ["Confusing layout", "Bad redesign"],
    ("UI", "positive"): ["Easy to use", "Simple and clean", "User friendly"],
    ("RS", "negative"): ["Not many restaurants"],
    ("RS", "positive"): ["Great selection", "Lots of choice"],
    ("PK", "negative"): ["Spilled everywhere"],
    ("PK", "positive"): ["Good packaging"],
    ("SB", "negative"): ["Plus is a scam", "Can't cancel Plus"],
    ("SB", "positive"): ["Plus is worth it"],
}
GENERIC_TITLES = {
    "negative": ["Disappointed", "Terrible", "Awful", "Never again", "Very bad", "Not good", "Worst app", "Ugh", "1 star", "Avoid"],
    "positive": ["Great app", "Love it", "Excellent", "Amazing", "5 stars", "Best delivery app", "Very good", "Perfect"],
    "mixed": ["It's ok", "Could be better", "Mixed", "Decent", "Average", "Good but...", "Almost there"],
    "neutral": ["Question", "Suggestion", "Feature request", "Request", "Feedback", "Idea", "Hmm"],
}

MISSPELL = [("received", "recieved"), ("definitely", "definately"), ("restaurant", "resturant"),
            ("because", "becuase"), ("you ", "u "), ("your ", "ur "), ("please", "pls"), ("really", "rly"),
            ("delivery", "delievery"), ("separate", "seperate"), ("though", "tho"), ("minutes", "mins"),
            ("order", "oder"), ("customer", "costumer"), ("arrived", "arrvied"), ("annoying", "anoying"),
            ("tomorrow", "tmrw"), ("people", "ppl"), ("thanks", "thx"), ("probably", "prob")]


def lc_first(s):
    if not s:
        return s
    first = s.split(" ", 1)[0]
    if first in ("I", "I'm", "I've", "I'd", "I'll") or first.startswith(("Swiftbite", "Plus", "Apple", "PayPal",
                                                                         "Google", "OTP", "ETA", "BOGO")):
        return s
    if first.startswith("{") or (len(first) > 1 and first[1].isupper()):
        return s
    return s[0].lower() + s[1:]


def noisify(text, overall):
    t = text
    r = random.random
    if r() < 0.15:
        for a, b in random.sample(MISSPELL, 3):
            if a in t:
                t = t.replace(a, b, 1)
    if r() < 0.10:
        t = t.replace("'", "")
    if r() < 0.10:
        t = t.lower()
    if r() < 0.13:
        e = random.choice(EMOJI[overall])
        t = t + (" " if r() < 0.8 else "") + e * (1 if r() < 0.75 else random.randint(2, 3))
    if r() < 0.07 and overall in ("negative", "positive"):
        t = re.sub(r"[.!]$", "!!!", t)
    if r() < 0.12:
        t = re.sub(r"\.$", "", t)
    if r() < 0.04:
        t = t.replace(". ", "... ", 1)
    if r() < 0.04 and overall == "negative":
        words = t.split(" ")
        idx = random.randrange(len(words))
        if len(words[idx]) > 3:
            words[idx] = words[idx].upper()
            t = " ".join(words)
    return t


# --------------------------------------------------------------------------
# Planning: overall sentiment -> aspect set -> text
# --------------------------------------------------------------------------
OVERALL_DIST = {"negative": 0.44, "positive": 0.35, "mixed": 0.105, "neutral": 0.105}
ASPECT_WEIGHTS = {
    "negative": {"AP": 25, "DT": 19, "OA": 14, "CS": 13, "RP": 13, "FQ": 8, "RD": 8, "PF": 8, "PR": 6, "TR": 5,
                 "UI": 2, "RS": 1, "PK": 2.5, "SB": 2},
    "positive": {"DT": 27, "UI": 19, "RD": 12, "FQ": 11, "RS": 9, "PR": 8, "CS": 6, "AP": 4, "TR": 7, "PF": 3,
                 "PK": 1, "SB": 1.5, "OA": 3, "RP": 2},
    "neutral": {"UI": 14, "RS": 9, "PR": 9, "AP": 9, "PF": 8, "TR": 7, "RP": 8, "SB": 3, "DT": 4, "CS": 6,
                "PK": 2, "OA": 4, "RD": 4, "FQ": 2},
}

usage = defaultdict(int)


def pick_least_used(pool, key_prefix):
    m = min(usage[(key_prefix, x)] for x in pool)
    cands = [x for x in pool if usage[(key_prefix, x)] <= m + 1]
    choice = random.choice(cands)
    usage[(key_prefix, choice)] += 1
    return choice


def weighted_sample(weights, k, exclude=()):
    items = [(a, w) for a, w in weights.items() if a not in exclude]
    chosen = []
    for _ in range(k):
        tot = sum(w for _, w in items)
        x = random.uniform(0, tot)
        acc = 0
        for i, (a, w) in enumerate(items):
            acc += w
            if x <= acc:
                chosen.append(a)
                items.pop(i)
                break
    return chosen


def plan_aspects(overall):
    if overall in ("positive", "negative"):
        k = 1 if random.random() < 0.86 else (2 if random.random() < 0.8 else 3)
        asp = weighted_sample(ASPECT_WEIGHTS[overall], k)
        return [(a, overall) for a in asp]
    if overall == "neutral":
        k = 1 if random.random() < 0.94 else 2
        asp = weighted_sample(ASPECT_WEIGHTS["neutral"], k)
        return [(a, "neutral") for a in asp]
    # mixed
    pos = weighted_sample(ASPECT_WEIGHTS["positive"], 1)[0]
    neg = weighted_sample(ASPECT_WEIGHTS["negative"], 1, exclude=(pos,))[0]
    pairs = [(pos, "positive"), (neg, "negative")]
    random.shuffle(pairs)
    if random.random() < 0.12:
        third_s = random.choice(["positive", "negative"])
        third = weighted_sample(ASPECT_WEIGHTS[third_s], 1, exclude=(pos, neg))[0]
        pairs.append((third, third_s))
    return pairs


def compose(overall, aspects, ctx):
    parts = []
    reused = False
    cores = []
    for a, s in aspects:
        pool = CORES[a][s]
        c = pick_least_used(pool, f"{a}:{s}")
        this_reused = usage[(f"{a}:{s}", c)] > 1
        reused = reused or this_reused
        c = fill(c, ctx)
        det = DETAILS.get((a, s))
        if det and random.random() < (0.75 if this_reused else 0.25):
            c = c + " " + fill(pick_least_used(det, f"det:{a}:{s}"), ctx)
        cores.append((s, c))
    p_open, p_ctx, p_close = 0.33, 0.18, 0.33
    if reused:
        p_open, p_ctx, p_close = 0.6, 0.35, 0.6
    has_open = random.random() < p_open
    first_txt = cores[0][1]
    is_q = first_txt.rstrip().endswith("?")
    is_req = bool(re.match(r"(Please|Can|Could|Would|Feature|Suggestion|Any)", first_txt))
    if overall == "neutral" and not (is_q or is_req):
        has_open = False
    if has_open:
        okey = "neutral_req" if overall == "neutral" and not is_q else overall
        parts.append(fill(pick_least_used(OPENERS[okey], "open:" + okey), ctx))
    if random.random() < p_ctx and overall != "mixed":
        parts.append(fill(pick_least_used(CONTEXTS[overall], "ctx:" + overall), ctx))
    prev_s = None
    for i, (s, c) in enumerate(cores):
        if i == 0:
            parts.append(c)
        else:
            if s != prev_s and "neutral" not in (s, prev_s):
                conn = random.choice(CONTRAST["to_neg" if s == "negative" else "to_pos"])
            else:
                conn = random.choice(SAME_CONNECT)
            parts.append(conn + (lc_first(c) if conn else c))
        prev_s = s
    if overall == "neutral" and not (is_q or is_req):
        pass
    elif random.random() < p_close or (reused and not has_open and random.random() < 0.7):
        parts.append(pick_least_used(CLOSERS[overall], "close:" + overall))
    sep = " " if random.random() < 0.93 else random.choice(["\n", "  ", " - "])
    return sep.join(parts)


def rating_for(overall):
    r = random.random()
    if overall == "positive":
        return 5 if r < 0.8 else 4
    if overall == "negative":
        return 1 if r < 0.78 else 2
    if overall == "mixed":
        return 3 if r < 0.5 else (2 if r < 0.75 else 4)
    return 3 if r < 0.4 else (4 if r < 0.8 else 5)


def title_for(overall, aspects):
    r = random.random()
    if r < 0.5 and overall in ("positive", "negative"):
        key = aspects[0]
        if key in TITLES:
            return random.choice(TITLES[key])
    if r < 0.12:
        return ""
    t = random.choice(GENERIC_TITLES[overall])
    if random.random() < 0.15:
        t = t.lower()
    return t


def reviewer(store):
    r = random.random()
    if r < 0.45:
        return f"{random.choice(FIRST)} {random.choice(LAST_INIT)}."
    if r < 0.8:
        return random.choice(HANDLES) + (str(random.randint(1, 99)) if random.random() < 0.4 else "")
    if r < 0.9:
        return random.choice(FIRST)
    return "A Google user" if store == "Google Play" else random.choice(FIRST) + str(random.randint(10, 999))


VERSIONS = [("5.9.0", date(2025, 11, 1)), ("5.9.2", date(2025, 12, 10)), ("6.0.0", date(2026, 1, 20)),
            ("6.0.1", date(2026, 2, 3)), ("6.1.0", date(2026, 3, 18)), ("6.1.3", date(2026, 5, 2)),
            ("6.2.0", date(2026, 6, 25)), ("6.2.1", date(2026, 7, 30)), ("6.3.0", date(2026, 9, 14))]


def version_for(d):
    eligible = [v for v, rel in VERSIONS if rel <= d]
    # most users are on latest or one behind
    if len(eligible) > 1 and random.random() < 0.25:
        return eligible[-2]
    return eligible[-1]


def build():
    start, end = date(2025, 11, 1), date(2026, 10, 30)
    span = (end - start).days

    overall_list = []
    STANDALONE.extend(STANDALONE_LONG)
    n_stand = len(STANDALONE)
    stand_overalls = Counter(o for _, _, o in STANDALONE)
    remaining = TARGET_FEEDBACK - n_stand
    for o, p in OVERALL_DIST.items():
        overall_list += [o] * max(0, round(TARGET_FEEDBACK * p) - stand_overalls[o])
    while len(overall_list) > remaining:
        overall_list.remove("negative")
    while len(overall_list) < remaining:
        overall_list.append("negative")
    random.shuffle(overall_list)

    rows = []
    seen = set()

    def meta():
        d = start + timedelta(days=random.randint(0, span))
        store = "App Store" if random.random() < 0.42 else "Google Play"
        v = version_for(d)
        return d, store, v

    for text, aspects, overall in STANDALONE:
        d, store, v = meta()
        ctx = {"version": v, "phone": random.choice(PHONES[store])}
        t = fill(text, ctx)
        assert t not in seen
        seen.add(t)
        rows.append(dict(date=d, store=store, app_version=v, overall=overall,
                         aspects=[(a, s) for a, s in aspects], text=t))

    for overall in overall_list:
        for _attempt in range(50):
            d, store, v = meta()
            aspects = plan_aspects(overall)
            ctx = {"version": v, "phone": random.choice(PHONES[store])}
            t = noisify(compose(overall, aspects, ctx), overall)
            if t not in seen:
                break
        seen.add(t)
        rows.append(dict(date=d, store=store, app_version=v, overall=overall, aspects=aspects, text=t))

    noise_texts = [".", "N/A", "test", "..", "na", "-", "Test review", "testing", "asdfgh", "?", "n/a", "x",
                   "...", "test 123", "N/A", ".", "-", "nothing", "no comment", "tst"]
    for i in range(NOISE_COUNT):
        d, store, v = meta()
        rows.append(dict(date=d, store=store, app_version=v, overall="neutral", aspects=[],
                         text=noise_texts[i % len(noise_texts)], noise=True))

    rows.sort(key=lambda r: (r["date"], random.random()), reverse=True)

    out_rows, items = [], []
    used_ids = set()
    for i, r in enumerate(rows, 1):
        rid = f"r{i:04d}"
        while True:
            store_id = ("gp:AOqpTO" if r["store"] == "Google Play" else "as:") + "%012x" % random.getrandbits(48)
            if store_id not in used_ids:
                used_ids.add(store_id)
                break
        if r.get("noise"):
            rating = random.choice([1, 3, 4, 5, 5])
            title = random.choice(["", "", ".", "test", "a"])
        else:
            rating = rating_for(r["overall"])
            title = title_for(r["overall"], r["aspects"])
        out_rows.append([store_id, r["date"].isoformat(), r["store"], r["app_version"], rating, reviewer(r["store"]),
                         title, r["text"]])
        items.append({
            "id": rid,
            "text": r["text"],
            "is_feedback": not r.get("noise", False),
            "aspects": [{"aspect": TAXONOMY[a][0], "sentiment": s} for a, s in r["aspects"]],
            "overall": r["overall"],
        })

    with open(HERE / "input.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["review_id", "date", "store", "app_version", "rating", "reviewer", "title", "review_text"])
        w.writerows(out_rows)

    labels = {
        "dataset": "app_reviews_csv",
        "domain": "food-delivery mobile app",
        "format": "CSV app-store review export",
        "input_file": "input.csv",
        "taxonomy": [{"aspect": n, "description": d} for n, d in TAXONOMY.values()],
        "items": items,
    }
    with open(HERE / "labels.json", "w", encoding="utf-8") as f:
        json.dump(labels, f, ensure_ascii=False, indent=2)
    return labels


# --------------------------------------------------------------------------
# Verification
# --------------------------------------------------------------------------
def near_dup_fraction(texts, thr=0.8):
    toks = [set(re.findall(r"[a-z0-9']+", t.lower())) for t in texts]
    flagged = set()
    for i in range(len(toks)):
        a = toks[i]
        if not a:
            continue
        for j in range(i + 1, len(toks)):
            b = toks[j]
            if not b:
                continue
            sm, lg = (len(a), len(b)) if len(a) < len(b) else (len(b), len(a))
            if sm / lg < thr:
                continue
            inter = len(a & b)
            if inter / (len(a) + len(b) - inter) >= thr:
                flagged.add(i)
                flagged.add(j)
    return len(flagged) / len(texts)


def verify(labels):
    with open(HERE / "input.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    items = labels["items"]
    assert len(rows) == len(items)
    for row, it in zip(rows, items):
        assert row["review_text"] == it["text"], (row["review_text"], it["text"])
    fb = [it for it in items if it["is_feedback"]]
    assert len(fb) == TARGET_FEEDBACK, len(fb)
    names = {t["aspect"] for t in labels["taxonomy"]}
    for it in fb:
        assert 1 <= len(it["aspects"]) <= 3
        assert all(a["aspect"] in names for a in it["aspects"])
        assert len({a["aspect"] for a in it["aspects"]}) == len(it["aspects"])
    n = len(fb)
    asp = Counter(a["aspect"] for it in fb for a in it["aspects"])
    shares = {k: v / n for k, v in asp.items()}
    top = max(shares.values())
    assert 0.18 <= top <= 0.30, top
    assert sum(1 for v in shares.values() if v < 0.04) >= 2
    overall = Counter(it["overall"] for it in fb)
    multi = sum(1 for it in fb if len(it["aspects"]) > 1) / n
    wc = [len(it["text"].split()) for it in fb]
    assert min(wc) >= 3 and max(wc) <= 120, (min(wc), max(wc))
    nd = near_dup_fraction([it["text"] for it in fb])
    assert nd <= 0.10, nd
    # rating consistency
    for row, it in zip(rows, items):
        if it["is_feedback"]:
            r = int(row["rating"])
            o = it["overall"]
            assert (o == "positive" and r >= 4) or (o == "negative" and r <= 2) or o in ("mixed", "neutral")

    print(f"input.csv rows: {len(rows)}  feedback: {n}  noise: {len(items) - n}")
    print("Aspect counts (items mentioning):")
    for k, v in asp.most_common():
        sc = Counter(a["sentiment"] for it in fb for a in it["aspects"] if a["aspect"] == k)
        print(f"  {k:28s} {v:4d} ({v / n:5.1%})  pos={sc['positive']} neg={sc['negative']} neu={sc['neutral']}")
    print("Overall:", {k: f"{v} ({v / n:.1%})" for k, v in overall.most_common()})
    print("Ratings:", dict(sorted(Counter(r["rating"] for r in rows).items())))
    print(f"Multi-aspect: {multi:.1%}   words min/median/max: {min(wc)}/{sorted(wc)[n // 2]}/{max(wc)}   near-dup(J>=0.8): {nd:.1%}")


if __name__ == "__main__":
    verify(build())
