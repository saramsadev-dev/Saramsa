"""Deterministic generator for the `hotel_json_strings` evaluation dataset.

Domain: "Cityline Hotels", a (fictional) mid-range city hotel chain.
Format: a plain JSON array of review strings (clean format, no noise rows).

Run from this folder:  ../../../.venv/Scripts/python.exe build.py
Writes input.json and labels.json, then verifies and prints a summary.
"""
import json
import random
import re
from collections import Counter, defaultdict
from pathlib import Path

SEED = 7310
random.seed(SEED)
HERE = Path(__file__).resolve().parent
TARGET_FEEDBACK = 200

TAXONOMY = {
    "ST": ("Staff & Service", "friendliness, helpfulness and professionalism of front desk, housekeeping and other staff"),
    "LO": ("Location", "proximity to sights, transit, restaurants, offices; neighbourhood and safety"),
    "CL": ("Cleanliness", "cleanliness of rooms, linens, carpets and public areas; housekeeping standards"),
    "RC": ("Room Comfort", "bed, pillows, room size, temperature/AC, furnishings and views"),
    "BF": ("Breakfast & Dining", "breakfast buffet, on-site restaurant and bar: food quality, variety, hours"),
    "NO": ("Noise", "street, neighbour, corridor, elevator or construction noise; soundproofing"),
    "CI": ("Check-in & Check-out", "speed and ease of arrival/departure, early check-in, late check-out, room readiness"),
    "VM": ("Value for Money", "price relative to quality, perceived value"),
    "BA": ("Bathroom", "shower, water pressure/temperature, toiletries, towels, bathroom condition"),
    "WF": ("Wi-Fi", "internet availability, speed and reliability"),
    "AM": ("Amenities", "gym, pool, lounge, business centre, in-room coffee, fridge and similar facilities"),
    "PK": ("Parking", "availability, cost and convenience of parking"),
    "BB": ("Booking & Billing", "reservations, rates honoured, deposits, unexpected charges, invoices"),
}

SLOTS = {
    "city": ["Boston", "Denver", "Chicago", "Seattle", "Austin", "Philadelphia", "Minneapolis", "Portland"],
    "nights": ["2 nights", "3 nights", "one night", "4 nights", "a week", "5 nights", "two nights"],
    "floor": ["3rd", "7th", "11th", "2nd", "9th", "14th"],
    "name": ["Maria", "Devon", "Priya", "Luis", "Hannah", "Marcus", "Aiko", "Tom", "Fatima", "Greg"],
    "price": ["$189", "$214", "$169", "$240", "$155", "$198", "$229"],
    "fee": ["$25", "$32", "$18", "$45", "$29"],
    "walk": ["5 minute", "10 minute", "two minute", "short", "7 minute"],
    "sight": ["the convention center", "the waterfront", "the stadium", "Old Town", "the museum district",
              "the main shopping street", "the financial district", "the theatre district"],
}


def fill(t, ctx=None):
    ctx = ctx or {}
    return re.sub(r"\{(\w+)\}", lambda m: ctx.get(m.group(1)) or random.choice(SLOTS[m.group(1)]), t)


CORES = {
    "ST": {
        "positive": [
            "The front desk staff were genuinely lovely, especially {name} who went out of her way to get us a room with a view.",
            "Staff were friendly and helpful from the moment we walked in.",
            "{name} at reception gave us a hand-drawn map of the best places to eat nearby, such a nice touch.",
            "Every single staff member we met smiled and said hello.",
            "Housekeeping was discreet and always left the room spotless and a little note.",
            "The concierge sorted out last minute theatre tickets for us, no idea how he managed it.",
            "When I mentioned it was our anniversary they left a bottle of prosecco in the room. Didn't expect that at all!",
            "Staff remembered our names after the first day, which made us feel really welcome.",
            "The night manager helped me print my boarding passes at 2am with zero fuss.",
            "Service was warm and professional, nothing was too much trouble.",
            "I left my charger in the room and they posted it to me the same week, free of charge.",
            "Bartender {name} made the best old fashioned I've had in ages and gave great tips on the area.",
            "Staff were attentive without being intrusive.",
            "The doorman helped with our bags and hailed cabs for us every morning.",
            "They brought up an extra crib and toys for our toddler without us even asking twice.",
            "Super accommodating staff, they moved us to a quieter room without any hassle.",
            "The team here are what make this hotel. Friendly, quick, always willing to help.",
            "Front desk was helpful with restaurant recommendations and even made bookings for us.",
            "Lovely staff throughout, from reception to the breakfast team.",
            "Called down for extra pillows and they were at the door within 5 minutes.",
        ],
        "negative": [
            "The woman at the front desk was rude and acted like we were bothering her.",
            "Asked three times for extra towels and they never came.",
            "Staff seemed completely overwhelmed and nobody could answer a simple question.",
            "Housekeeping walked in on us twice despite the do not disturb sign.",
            "The manager was dismissive when we raised a complaint, just shrugged and said 'it's an old building'.",
            "Reception staff spent more time on their phones than helping guests.",
            "Nobody greeted us, no help with bags, felt like an inconvenience.",
        ],
        "neutral": [
            "Is there someone at the front desk 24 hours? We arrive around 1am.",
            "Staff were fine, polite enough.",
            "Can staff hold luggage after check-out? Our flight is in the evening.",
        ],
    },
    "LO": {
        "positive": [
            "Location is unbeatable, {walk} walk to {sight} and loads of restaurants on the doorstep.",
            "Perfect location for exploring {city} on foot.",
            "Right next to the subway station so getting around was super easy.",
            "Great location, felt safe walking back late at night.",
            "Couldn't ask for a better spot, everything we wanted to see was within walking distance.",
            "Handy for {sight}, I walked to my meetings every day.",
            "The neighbourhood is lovely, lots of cafes and a farmers market on Saturday.",
            "Location was ideal for a work trip, 10 minutes from the office and easy to get to from the airport.",
            "Central location but on a quiet side street, best of both worlds.",
            "Close to great bars and restaurants, we didn't need a car once.",
            "Brilliant location right in the heart of downtown.",
            "Airport shuttle stop is right outside, made travel so easy.",
            "Easy walk to {sight} and the train station.",
            "You really can't beat the location.",
            "Location was the main reason we booked and it didn't disappoint.",
            "Within walking distance of pretty much everything in {city}.",
        ],
        "negative": [
            "The area around the hotel felt a bit sketchy at night, wouldn't walk back alone.",
            "Location is further from downtown than the website suggests, we needed an Uber everywhere.",
        ],
        "neutral": [
            "The hotel is about a 15 minute walk from {sight}.",
            "How far is the hotel from the airport by public transport?",
            "It's on the edge of downtown, near the highway exit.",
            "Is the hotel within walking distance of {sight}?",
        ],
    },
    "CL": {
        "positive": [
            "Room was spotlessly clean.",
            "Everything was immaculate, bathroom sparkling and the sheets smelled fresh.",
            "Very clean throughout, you can tell housekeeping takes pride in their work.",
            "Super clean room and the lobby is always tidy.",
            "Cleanliness was excellent, no complaints at all.",
            "The room was clean and fresh, even the carpets looked new.",
            "Clean, clean, clean. As someone who checks everything, I was impressed.",
            "Our room was cleaned daily and to a really high standard.",
            "Spotless room, crisp white linen.",
            "Very clean hotel, nothing like some of the reviews I read before booking.",
            "Room was really clean and smelled nice when we arrived.",
            "Hygiene standards were obviously high, everything wiped down and sealed.",
        ],
        "negative": [
            "Found hair in the bed and the bathroom sink.",
            "The carpet was stained and the room smelled musty.",
            "There was dust everywhere, under the bed was disgusting.",
            "Sheets had a stain on them when we arrived. Had to ask for them to be changed.",
            "Room hadn't been cleaned properly, there were crumbs on the desk and a used cup by the kettle.",
            "Mould around the window frame and in the shower grout.",
            "Housekeeping didn't come at all for the first two days of our stay.",
            "Found a dirty sock under the bed that definitely wasn't ours.",
        ],
        "neutral": ["Is daily housekeeping included or do you have to request it?"],
    },
    "RC": {
        "positive": [
            "The bed was incredibly comfortable, slept like a baby.",
            "Room was bigger than expected and nicely decorated.",
            "Great view of the skyline from our {floor} floor room.",
            "Comfy bed, good pillows and blackout curtains that actually work.",
            "The room was modern and cosy with a really comfortable mattress.",
            "AC worked perfectly, which was a relief in the July heat.",
            "Loved the big windows and the little seating area by the window.",
            "Best night's sleep I've had in a hotel in years, the beds are fantastic.",
            "Room was compact but very well designed, plenty of storage.",
            "The suite upgrade was gorgeous, separate living area and a huge bed.",
        ],
        "negative": [
            "The bed was rock hard and the pillows were flat as pancakes.",
            "Room was tiny, we could barely open both suitcases at the same time.",
            "The AC was either freezing or not working at all, no in-between.",
            "Furniture was tired and worn, the chair had a rip in it.",
            "Our room faced a brick wall, no natural light whatsoever.",
            "Heating didn't work and it was snowing outside. They brought us a small fan heater after an hour.",
            "Mattress sagged in the middle, woke up with a sore back every day.",
        ],
        "neutral": [
            "Are there rooms with two queen beds? The booking site only shows kings.",
            "Room was standard, about what you'd expect for a city hotel.",
            "Do the rooms have a fridge and microwave?",
        ],
    },
    "BF": {
        "positive": [
            "Breakfast was excellent, loads of choice and the omelette station was a highlight.",
            "The breakfast buffet had everything, fresh fruit, pastries, hot food, good coffee.",
            "Breakfast staff were lovely and the food was fresh and replenished constantly.",
            "Great breakfast included in the rate, the pancakes are worth getting up for.",
            "The restaurant downstairs is really good, we ate there twice.",
            "Good breakfast with proper gluten free options, which is rare.",
            "Breakfast was a big step up from the usual hotel spread.",
            "The rooftop bar has great cocktails and an amazing sunset view.",
            "Really nice breakfast, the local bakery pastries were a treat.",
        ],
        "negative": [
            "Breakfast was a let-down, lukewarm eggs and the same few items every day.",
            "Breakfast ran out of almost everything by 9am and wasn't restocked.",
            "Coffee at breakfast was undrinkable.",
            "Hotel restaurant was overpriced and the food was mediocre at best.",
            "Breakfast area was chaotic, not enough tables and dirty plates everywhere.",
        ],
        "neutral": [
            "What time does breakfast start on weekends?",
            "Breakfast is continental, cereal, toast, yoghurt and fruit.",
            "Is breakfast included in all room rates or only some?",
            "Is there a vegan option at breakfast?",
        ],
    },
    "NO": {
        "positive": [
            "Surprisingly quiet considering it's right in the city centre.",
            "Room was really quiet, couldn't hear the street or the neighbours at all.",
            "Great soundproofing, slept through the night despite the busy street below.",
        ],
        "negative": [
            "Paper thin walls, we could hear every word of the couple next door.",
            "Room was right next to the elevator and it pinged all night long.",
            "Construction next door started at 7am every day, nobody warned us when we booked.",
            "The street noise was unbearable, sirens and traffic until 3am.",
            "Loud groups in the corridor at 2am and security did nothing.",
            "The ice machine outside our door rumbled all night.",
            "Bar music from downstairs came through the floor until after midnight.",
            "Couldn't sleep because of the noisy air vents and banging pipes.",
        ],
        "neutral": [
            "Are the rooms on the higher floors quieter? Light sleeper here.",
            "Our room faced the street, so you do hear some traffic.",
        ],
    },
    "CI": {
        "positive": [
            "Check-in was quick and easy, we were in our room within 5 minutes.",
            "They let us check in early at 11am which was a lifesaver after a red-eye flight.",
            "Late check-out was no problem and free of charge.",
            "Mobile check-in worked perfectly, skipped the queue entirely.",
            "Check-out was a breeze, the invoice was emailed before we'd even left the lobby.",
        ],
        "negative": [
            "Waited over 40 minutes to check in with only one person at the desk.",
            "Room wasn't ready until 5:30pm even though check-in is supposed to be 3pm.",
            "They lost our reservation at check-in and it took an hour to sort out.",
            "Asked for a late check-out and they wanted to charge {fee} per hour.",
            "Key cards stopped working three times during our stay, had to go back to reception each time.",
            "Check-out queue was ridiculous, almost missed our train.",
        ],
        "neutral": [
            "What time is check-in? The confirmation email doesn't say.",
            "Can you request early check-in in advance or only on the day?",
            "Check-in is at 4pm and check-out at 11am.",
            "Is there a self check-in kiosk for late arrivals?",
        ],
    },
    "VM": {
        "positive": [
            "Great value for money, especially for this part of the city.",
            "For {price} a night, this was a steal compared to the other hotels nearby.",
            "Really good value considering breakfast was included.",
            "Excellent value, you get a lot more than you pay for.",
            "Very reasonably priced for what you get.",
            "Honestly better than hotels I've paid double for.",
        ],
        "negative": [
            "Way overpriced for what it is. {price} a night for a room this basic is a joke.",
            "Not worth the money at all.",
            "For the price we paid we expected a lot more.",
            "You're paying for the brand, not the room.",
            "Poor value, you could get a much nicer place for the same money a few blocks away.",
        ],
        "neutral": [
            "Prices go up a lot during conventions, so book early.",
            "Do you offer discounts for longer stays?",
            "Is there a corporate rate for repeat business travellers?",
        ],
    },
    "BA": {
        "positive": [
            "Great shower with excellent water pressure.",
            "Bathroom was modern with a rainfall shower and nice toiletries.",
            "Lovely fluffy towels and the bathroom was spotless.",
            "Loved the big walk-in shower.",
        ],
        "negative": [
            "The shower was either scalding or ice cold, couldn't get it right.",
            "Water pressure was terrible, more of a dribble than a shower.",
            "The bathroom door didn't close properly and the toilet kept running all night.",
            "Towels were thin and scratchy, and only two for three people.",
            "Shower drain was blocked so the bathroom flooded every time.",
            "Grout was black and the bathtub had a crack in it.",
        ],
        "neutral": [
            "Do the rooms have bathtubs or just showers?",
            "Toiletries are refillable dispensers rather than little bottles.",
        ],
    },
    "WF": {
        "positive": [
            "Wi-Fi was fast and free, could easily join video calls from the room.",
            "Internet was super reliable, streamed Netflix every night with no issues.",
        ],
        "negative": [
            "Wi-Fi was painfully slow and kept dropping out, useless for work.",
            "The internet didn't work at all in our room, only in the lobby.",
            "Had to pay extra for 'premium' Wi-Fi just to be able to send emails. In 2026.",
            "Wi-Fi login page kept kicking me out every hour.",
        ],
        "neutral": [
            "Is the Wi-Fi fast enough for video calls? I'll be working remotely.",
            "Wi-Fi is free but you need to log in with your room number every day.",
        ],
    },
    "AM": {
        "positive": [
            "The gym was small but well equipped and open 24 hours.",
            "Loved the rooftop pool, perfect after a day of walking around the city.",
            "The free coffee and snacks in the lobby lounge were a nice touch.",
            "The business centre was handy for printing and quiet meetings.",
        ],
        "negative": [
            "The pool was closed for 'maintenance' our entire stay, which was the main reason we booked.",
            "The gym is a cupboard with one treadmill that doesn't work.",
            "No fridge in the room and no ice machine on our floor.",
            "The kettle and coffee machine in the room were both broken.",
        ],
        "neutral": [
            "Is the pool heated? Thinking of visiting in October.",
            "What are the gym hours?",
            "Is there a laundry room for guests?",
            "Do you have EV charging?",
        ],
    },
    "PK": {
        "positive": ["Parking was easy, secure underground garage right under the hotel.",
                     "Free parking, which is unheard of downtown."],
        "negative": ["Parking was {fee} a night and the garage was a 10 minute walk away.",
                     "Valet took 40 minutes to bring our car back and we missed our dinner reservation."],
        "neutral": ["Parking is valet only, {fee} per night.", "Is there parking for oversized vehicles? We have a van."],
    },
    "BB": {
        "positive": ["Booking directly on the website got us a better rate and a free upgrade.",
                     "Billing was clear and they refunded our deposit straight away."],
        "negative": ["They charged a {fee} 'destination fee' at check-out that was never mentioned when we booked.",
                     "Our deposit took three weeks to come back and nobody answered emails about it.",
                     "Booked a king room and got two singles pushed together, and they still charged the king rate.",
                     "We were double charged for the room and it took four phone calls to fix."],
        "neutral": ["Can I get an invoice with my company name on it after the stay?",
                    "What is the cancellation policy for prepaid rates?"],
    },
}

DETAILS = {
    ("ST", "positive"): ["Honestly can't praise them enough.", "Made the whole trip."],
    ("ST", "negative"): ["Not the welcome you want after a long journey.", "Really put a damper on the trip."],
    ("CL", "negative"): ["Not what you expect from a hotel at this level.", "We ended up wiping things down ourselves."],
    ("CL", "positive"): ["You could eat off the floor."],
    ("NO", "negative"): ["Earplugs did nothing.", "Barely got four hours of sleep a night."],
    ("RC", "negative"): ["Asked to change rooms but they were fully booked."],
    ("RC", "positive"): ["Didn't want to get out of bed in the morning."],
    ("LO", "positive"): ["We walked everywhere.", "Saved a fortune on taxis."],
    ("BF", "positive"): ["Worth getting up early for."],
    ("CI", "negative"): ["Not a great first impression."],
    ("VM", "negative"): ["Felt ripped off."],
}

CONTEXTS = ["Stayed {nights} for a conference.", "We were in town for a wedding.", "Business trip, {nights}.",
            "Weekend getaway with my wife.", "Stayed here with two kids for a long weekend.",
            "Third time staying at a Cityline.", "Booked last minute after our flight was cancelled.",
            "Stayed {nights} in {city} for work.", "Came for a concert and stayed {nights}.",
            "Girls' trip to {city}, stayed {nights}.", "We stayed {nights} at the {city} location.",
            "Our first time in {city}.", "Stayed here for my mum's 60th birthday.", "Solo trip, {nights}.",
            "Visited in March for a long weekend.", "Stayed over Thanksgiving.", "Quick overnight stay before a cruise.",
            "Stayed {nights} on a road trip.", "Family visit, {nights}."]
OPENERS = {
    "positive": ["What a lovely stay!", "Fantastic hotel.", "Can't fault it.", "Really enjoyed our stay.",
                 "Exceeded expectations.", "Would happily stay again.", "Great hotel.", "Very pleasant stay.",
                 "Absolutely loved it.", "Lovely experience overall."],
    "negative": ["Very disappointing stay.", "Not great.", "Where to start.", "Would not stay again.",
                 "Avoid if you can.", "Really let down by this hotel.", "Not what we expected.", "Terrible experience."],
    "mixed": ["Mixed experience.", "It was ok.", "Some good, some bad.", "Decent but with some issues.",
              "Not bad, but not great either."],
    "neutral": ["Quick question.", "Hi,", "Question before we book:"],
    "neutral_stmt": ["A few notes for other travellers.", "For anyone planning a stay:", "FYI for others,"],
}
CLOSERS = {
    "positive": ["Would definitely stay again.", "Will be back next time I'm in {city}.", "Highly recommend!",
                 "Thank you Cityline!", "Already booked our next stay.", "10/10.", "Five stars from us.",
                 "Recommended without hesitation."],
    "negative": ["Won't be back.", "Can't recommend.", "Very disappointing stay overall.", "Never again.",
                 "Management needs to sort this out.", "Expected much better from Cityline."],
    "mixed": ["Might give it another chance.", "Fine for a night or two.", "Hope they fix these things.",
              "Three stars."],
    "neutral": ["Thanks.", "Thanks in advance!", ""],
}
SAME_CONNECT = ["", "", "Also, ", "And ", "On top of that, ", "Plus "]
CONTRAST = {"to_neg": ["But ", "However, ", "Only downside: ", "That said, ", "Unfortunately "],
            "to_pos": ["But ", "On the plus side, ", "That said, ", "To be fair, ", "Thankfully "]}

STANDALONE = [
    ("Stayed 3 nights at the Midtown location. Room was clean, bed comfy, staff friendly. The only thing I'd say is the walls are thin, I could hear my neighbour's TV until midnight. Otherwise great.", [("CL", "positive"), ("RC", "positive"), ("NO", "negative")], "mixed"),
    ("Oh I just loved being woken up at 6am by a jackhammer. Really adds to the city experience. Nobody mentioned the construction when we booked.", [("NO", "negative")], "negative"),
    ("Five star service at a three star price. {name} on the front desk deserves a raise.", [("ST", "positive"), ("VM", "positive")], "positive"),
    ("Great hotel, great location, great staff. That's it, that's the review.", [("LO", "positive"), ("ST", "positive")], "positive"),
    ("perfect location!! walked everywhere, didnt need a single uber the whole weekend lol", [("LO", "positive")], "positive"),
    ("The photos online must be from 2010. Everything looks tired, the carpet is threadbare, and there's a weird smell in the corridors. For {price} a night I expected far better.", [("RC", "negative"), ("CL", "negative"), ("VM", "negative")], "negative"),
    ("I travel for work every week and Cityline is my go-to. Consistent rooms, reliable Wi-Fi, quick check-in, decent breakfast. Not fancy, but you always know what you'll get, and that matters when you're on the road.", [("WF", "positive"), ("CI", "positive"), ("BF", "positive")], "positive"),
    ("Booked a 'city view' room and got a view of an air conditioning unit. Asked to change and was told it's 'technically a city view'. Sure.", [("RC", "negative"), ("ST", "negative")], "negative"),
    ("We arrived exhausted with two toddlers after a 12 hour journey and the front desk had our room ready early, brought up a crib and gave the kids little teddy bears. I nearly cried. Thank you!", [("ST", "positive"), ("CI", "positive")], "positive"),
    ("Clean and well located but breakfast was disappointing. Same cold scrambled eggs every day.", [("CL", "positive"), ("LO", "positive"), ("BF", "negative")], "mixed"),
    ("Nice staff, terrible beds. My back still hurts.", [("ST", "positive"), ("RC", "negative")], "mixed"),
    ("Does the hotel have a shuttle to the cruise terminal, and if so how often does it run?", [("AM", "neutral")], "neutral"),
    ("Stayed one night for a conference at the convention center next door. Room was as described. Checked out early so didn't try breakfast.", [("RC", "neutral")], "neutral"),
    ("The hotel is in a converted office building so rooms are a bit unusual in layout. Ours had a pillar in the middle.", [("RC", "neutral")], "neutral"),
    ("Can you bring pets? We have a small dog.", [("AM", "neutral")], "neutral"),
    ("Honestly the best hotel stay I've had in years. From the warm welcome to the spotless room to the incredible breakfast, every detail was perfect. The rooftop bar at sunset is a must. We'll be back for sure.", [("ST", "positive"), ("CL", "positive"), ("BF", "positive")], "positive"),
    ("Absolutely shocking. Booked months in advance, arrived to be told they'd overbooked and we were being 'walked' to another hotel 20 minutes away. No apology, no compensation, nothing. On our anniversary.", [("BB", "negative"), ("ST", "negative")], "negative"),
    ("Room was fine, location fine, price fine. Nothing to rave about, nothing to complain about.", [("RC", "neutral"), ("LO", "neutral"), ("VM", "neutral")], "neutral"),
    ("Lovely room and a great location, but the Wi-Fi is a joke. Kept disconnecting during my work calls and the 'tech support' number just rang out.", [("RC", "positive"), ("LO", "positive"), ("WF", "negative")], "mixed"),
    ("Second stay here and it's gone downhill. Breakfast has been cut back, the gym is closed and the room hadn't been properly cleaned. Staff were still nice though.", [("BF", "negative"), ("AM", "negative"), ("CL", "negative")], "negative"),
    ("Good hotel for the price. Small rooms but very clean and the location is great for exploring.", [("VM", "positive"), ("CL", "positive"), ("LO", "positive")], "positive"),
    ("We had an issue with the shower on night one and maintenance came up within 10 minutes and fixed it. Great response.", [("ST", "positive")], "positive"),
    ("Not a single complaint. Clean, quiet, comfortable. Exactly what you need after a long day of meetings.", [("CL", "positive"), ("NO", "positive"), ("RC", "positive")], "positive"),
    ("Hidden 'amenity fee' of {fee}/night for a gym we didn't use and a pool that was closed. Read the fine print, people.", [("BB", "negative"), ("AM", "negative")], "negative"),
    ("Cozy room, amazing location, BUT the street noise on Friday and Saturday night was something else. Ask for a room at the back.", [("RC", "positive"), ("LO", "positive"), ("NO", "negative")], "mixed"),
    ("Stayed for a week while our house was being renovated. Staff got to know us, housekeeping was flexible with our schedule and the kitchenette made it feel like home. Couldn't have asked for more.", [("ST", "positive"), ("AM", "positive")], "positive"),
    ("Booked through a third-party site and the hotel had no record of it. Front desk sorted it eventually but it took 45 minutes.", [("BB", "negative"), ("CI", "negative")], "negative"),
    ("Great stay! Thanks to everyone at the front desk 😊", [("ST", "positive")], "positive"),
    ("We booked the Harbourfront property for four nights for our 10th anniversary and I wish I could say it was special. Check-in took nearly an hour because the system was down, and when we finally got to our room on the {floor} floor it hadn't been cleaned, there were towels on the floor and an empty wine bottle by the bed. We were moved, but the second room looked straight onto the bins. The front desk apologised and gave us a drinks voucher, which was kind, but honestly the whole thing left a sour taste. For what we paid we expected far more.", [("CI", "negative"), ("CL", "negative"), ("VM", "negative")], "negative"),
    ("I was nervous after reading some of the older reviews but our stay was great. We had a corner room on a high floor with huge windows, a really comfortable king bed and a decent little work desk. Housekeeping kept it spotless. The breakfast isn't fancy but there's a good range and the coffee is proper coffee. The best part was the location, five minutes from the station and right next to a fantastic little Italian place. Only small gripe is the elevators are slow at checkout time, but that's minor.", [("RC", "positive"), ("CL", "positive"), ("LO", "positive")], "positive"),
]

MISSPELL = [("definitely", "definately"), ("comfortable", "comfortible"), ("because", "becuase"),
            ("really", "realy"), ("breakfast", "breakfest"), ("though", "tho"), ("recommend", "reccomend"),
            ("accommodating", "accomodating"), ("separate", "seperate"), ("received", "recieved")]


def lc_first(s):
    first = s.split(" ", 1)[0]
    if first in ("I", "I'm", "I've", "I'd") or first.startswith(("{", "Cityline", "Wi-Fi", "AC", "Netflix")):
        return s
    if len(first) > 1 and first[1].isupper():
        return s
    return s[0].lower() + s[1:]


def noisify(t, overall):
    r = random.random
    if r() < 0.12:
        for a, b in random.sample(MISSPELL, 3):
            t = t.replace(a, b, 1)
    if r() < 0.05:
        t = t.lower()
    if r() < 0.06:
        t = t.replace("'", "")
    if r() < 0.06 and overall in ("positive", "negative"):
        t += " " + random.choice({"positive": ["😊", "👍", "❤️", "🙌"], "negative": ["😡", "👎", "😞"]}[overall])
    if r() < 0.08:
        t = re.sub(r"\.$", "", t)
    return t


OVERALL_DIST = {"positive": 0.58, "negative": 0.18, "mixed": 0.13, "neutral": 0.11}
ASPECT_WEIGHTS = {
    "positive": {"ST": 30, "LO": 22, "CL": 14, "RC": 14, "BF": 11, "CI": 6, "VM": 7, "BA": 3, "AM": 4, "WF": 2,
                 "NO": 2, "PK": 1, "BB": 0.5},
    "negative": {"NO": 16, "CL": 14, "ST": 11, "RC": 10, "BF": 8, "CI": 10, "VM": 9, "BA": 9, "WF": 7, "AM": 5,
                 "PK": 2.5, "BB": 2, "LO": 2},
    "neutral": {"LO": 10, "PK": 5, "BF": 7, "CI": 8, "AM": 7, "WF": 4, "RC": 4, "ST": 3, "VM": 4, "BB": 1.5,
                "NO": 3, "BA": 3, "CL": 1},
}

usage = defaultdict(int)


def pick_least_used(pool, key):
    m = min(usage[(key, x)] for x in pool)
    c = random.choice([x for x in pool if usage[(key, x)] == m])
    usage[(key, c)] += 1
    return c


def weighted_sample(weights, k, exclude=()):
    items = [(a, w) for a, w in weights.items() if a not in exclude]
    out = []
    for _ in range(k):
        x = random.uniform(0, sum(w for _, w in items))
        acc = 0
        for i, (a, w) in enumerate(items):
            acc += w
            if x <= acc:
                out.append(a)
                items.pop(i)
                break
    return out


def plan_aspects(overall):
    if overall in ("positive", "negative"):
        k = 1 if random.random() < 0.92 else (2 if random.random() < 0.8 else 3)
        return [(a, overall) for a in weighted_sample(ASPECT_WEIGHTS[overall], k)]
    if overall == "neutral":
        k = 1 if random.random() < 0.9 else 2
        return [(a, "neutral") for a in weighted_sample(ASPECT_WEIGHTS["neutral"], k)]
    pos = weighted_sample(ASPECT_WEIGHTS["positive"], 1)[0]
    neg = weighted_sample(ASPECT_WEIGHTS["negative"], 1, exclude=(pos,))[0]
    pairs = [(pos, "positive"), (neg, "negative")]
    if random.random() < 0.3:
        pairs.reverse()
    if random.random() < 0.08:
        s3 = random.choice(["positive", "negative"])
        pairs.append((weighted_sample(ASPECT_WEIGHTS[s3], 1, exclude=(pos, neg))[0], s3))
    return pairs


def compose(overall, aspects):
    ctx = {"city": random.choice(SLOTS["city"])}
    parts = []
    if random.random() < 0.3:
        parts.append(("__OPEN__", overall))
    if random.random() < (0.45 if overall != "neutral" else 0.25):
        parts.append(fill(pick_least_used(CONTEXTS, "ctx"), ctx))
    prev = None
    for i, (a, s) in enumerate(aspects):
        c = fill(pick_least_used(CORES[a][s], f"{a}:{s}"), ctx)
        if (a, s) in DETAILS and random.random() < 0.3:
            c += " " + pick_least_used(DETAILS[(a, s)], f"d{a}{s}")
        if i:
            if s != prev and "neutral" not in (s, prev):
                conn = random.choice(CONTRAST["to_neg" if s == "negative" else "to_pos"])
            else:
                conn = random.choice(SAME_CONNECT)
            c = conn + (lc_first(c) if conn else c)
        parts.append(c)
        prev = s
    is_q = "?" in parts[-1]
    if parts and isinstance(parts[0], tuple):
        key = overall if overall != "neutral" or is_q else "neutral_stmt"
        parts[0] = pick_least_used(OPENERS[key], "open" + key)
    if random.random() < 0.4 and (overall != "neutral" or is_q):
        cl = fill(pick_least_used(CLOSERS[overall], "close" + overall), ctx)
        if cl:
            parts.append(cl)
    sep = " " if random.random() < 0.9 else "\n\n"
    return sep.join(parts)


def build():
    stand_o = Counter(o for _, _, o in STANDALONE)
    plan = []
    for o, p in OVERALL_DIST.items():
        plan += [o] * max(0, round(TARGET_FEEDBACK * p) - stand_o[o])
    remaining = TARGET_FEEDBACK - len(STANDALONE)
    while len(plan) > remaining:
        plan.remove("positive")
    while len(plan) < remaining:
        plan.append("positive")
    random.shuffle(plan)

    entries, seen = [], set()
    for text, aspects, overall in STANDALONE:
        t = fill(text)
        seen.add(t)
        entries.append((t, aspects, overall))
    for overall in plan:
        for _ in range(50):
            aspects = plan_aspects(overall)
            t = noisify(compose(overall, aspects), overall)
            if t not in seen:
                break
        seen.add(t)
        entries.append((t, aspects, overall))
    random.shuffle(entries)

    with open(HERE / "input.json", "w", encoding="utf-8") as f:
        json.dump([t for t, _, _ in entries], f, ensure_ascii=False, indent=2)

    items = [{"id": f"h{i:04d}", "text": t, "is_feedback": True,
              "aspects": [{"aspect": TAXONOMY[a][0], "sentiment": s} for a, s in asp], "overall": o}
             for i, (t, asp, o) in enumerate(entries, 1)]
    labels = {"dataset": "hotel_json_strings", "domain": "mid-range city hotel chain",
              "format": "JSON array of review strings", "input_file": "input.json",
              "taxonomy": [{"aspect": n, "description": d} for n, d in TAXONOMY.values()], "items": items}
    with open(HERE / "labels.json", "w", encoding="utf-8") as f:
        json.dump(labels, f, ensure_ascii=False, indent=2)
    return labels


def near_dup_fraction(texts, thr=0.8):
    toks = [set(re.findall(r"[a-z0-9']+", t.lower())) for t in texts]
    flagged = set()
    for i in range(len(toks)):
        for j in range(i + 1, len(toks)):
            a, b = toks[i], toks[j]
            inter = len(a & b)
            if inter / (len(a) + len(b) - inter) >= thr:
                flagged |= {i, j}
    return len(flagged) / len(texts)


def verify(labels):
    data = json.load(open(HERE / "input.json", encoding="utf-8"))
    assert isinstance(data, list) and all(isinstance(x, str) for x in data)
    items = labels["items"]
    assert len(data) == len(items) == TARGET_FEEDBACK
    assert all(d == it["text"] for d, it in zip(data, items))
    assert len(set(data)) == len(data)
    names = {t["aspect"] for t in labels["taxonomy"]}
    for it in items:
        assert 1 <= len(it["aspects"]) <= 3 and all(a["aspect"] in names for a in it["aspects"])
        assert len({a["aspect"] for a in it["aspects"]}) == len(it["aspects"])
    n = len(items)
    asp = Counter(a["aspect"] for it in items for a in it["aspects"])
    top = max(asp.values()) / n
    assert 0.18 <= top <= 0.30, top
    assert sum(1 for v in asp.values() if v / n < 0.04) >= 2
    wc = [len(t.split()) for t in data]
    assert min(wc) >= 3 and max(wc) <= 120, (min(wc), max(wc))
    nd = near_dup_fraction(data)
    assert nd <= 0.10, nd
    overall = Counter(it["overall"] for it in items)
    multi = sum(1 for it in items if len(it["aspects"]) > 1) / n
    print(f"input.json strings: {len(data)}  feedback: {n}")
    print("Aspect counts (items mentioning):")
    for k, v in asp.most_common():
        sc = Counter(a["sentiment"] for it in items for a in it["aspects"] if a["aspect"] == k)
        print(f"  {k:22s} {v:4d} ({v / n:5.1%})  pos={sc['positive']} neg={sc['negative']} neu={sc['neutral']}")
    print("Overall:", {k: f"{v} ({v / n:.1%})" for k, v in overall.most_common()})
    print(f"Multi-aspect: {multi:.1%}   words min/median/max: {min(wc)}/{sorted(wc)[n // 2]}/{max(wc)}   near-dup(J>=0.8): {nd:.1%}")


if __name__ == "__main__":
    verify(build())
