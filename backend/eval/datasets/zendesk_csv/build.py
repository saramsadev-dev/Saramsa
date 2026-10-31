"""Build the `zendesk_csv` evaluation dataset.

Fashion e-commerce store ("Marlow Lane"), helpdesk ticket export as CSV:
    id,created_at,status,requester_email,subject,description,tags
`description` holds realistic messy bodies (plain, multi-line, simple HTML, signatures,
"Sent from my iPhone", the odd quoted reply).  Label `text` == the description cell verbatim.
System/bot/spam rows are noise items (is_feedback=false).

Run:  ../../../.venv/Scripts/python.exe build.py   (from this folder)
"""
import csv
import json
import random
import re
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

random.seed(4815162342)
HERE = Path(__file__).resolve().parent
TARGET_FEEDBACK = 500
N_GENERATED = 470  # + 30 hand-written full tickets

TAXONOMY = [
    ("Returns & Refunds", "return process, return labels/portal, refund timing, amount and method, exchanges"),
    ("Delivery & Shipping", "delivery speed, tracking, couriers, missing/late parcels, click & collect, customs"),
    ("Sizing & Fit", "whether items fit as expected, size guide accuracy, consistency between styles"),
    ("Product Quality", "fabric, construction, durability, colour accuracy, faults and defects"),
    ("Customer Service", "responsiveness, helpfulness and attitude of support via email, chat, phone and social"),
    ("Website & App", "browsing, search/filters, account and login, checkout flow, app stability"),
    ("Payments", "card/PayPal/Klarna/gift-card payments, double charges, pending authorisations"),
    ("Order Accuracy", "wrong item, wrong size/colour sent, missing items from an order"),
    ("Promotions & Discounts", "discount codes, sales, student/loyalty discounts, price changes"),
    ("Stock Availability", "out-of-stock sizes, restocks, pre-orders and cancellations due to stock"),
    ("Packaging", "packaging condition, amount of plastic, oversized boxes, presentation"),
]
CODES = {"RR": "Returns & Refunds", "DL": "Delivery & Shipping", "SZ": "Sizing & Fit", "PQ": "Product Quality",
         "CS": "Customer Service", "WEB": "Website & App", "PAY": "Payments", "OA": "Order Accuracy",
         "PRO": "Promotions & Discounts", "STK": "Stock Availability", "PKG": "Packaging"}
SENT = {"-": "negative", "+": "positive", "~": "neutral"}

# --------------------------------------------------------------------------------------
# Snippet bank.  "CODES | text".  [a|b|c] = random alternative, {slot} = filled per ticket.
# The first code is the snippet's primary aspect; extra codes are labelled too.
# --------------------------------------------------------------------------------------
SNIPPETS = r"""
RR- | I sent the {item} back on {date} and [still no refund|I still haven't been refunded|there's still no sign of my money]. It's been {days} days and your site says 5-7 working days.
RR- | Returned two items via the [Evri|InPost|Post Office] drop off, I have the proof of postage, and now you're telling me you never received them??
RR- | Refund came through but it's {amt} short. You've deducted a return fee that nobody mentioned when I ordered.
RR-,PQ- | Why do I have to pay £2.95 to return something that arrived [damaged|with a hole in it|with a broken zip]?? That's your mistake not mine
RR- | The returns portal won't let me select the {item}, it just says 'item not eligible for return'. It's well within 28 days.
RR- | Refund status has said 'processing' for [3 weeks|nearly a month|{days} days]. What exactly is being processed?
RR- | you refunded me as store credit when I [specifically|clearly] chose refund to card. I don't want credit, I want my money back
RR-,OA- | Exchanged a size 10 for a 12 and you sent [another 10|the 10 back to me]. Now I have to return it AGAIN.
RR- | Got an email saying my return was rejected because the tags were removed. The tags were never on it when it arrived!
RR-,CS- | Still waiting on my refund for order {order}. I've emailed [3|4|three] times now and just get the automated 'we've received your message' reply.
RR-,WEB- | The return label generator just keeps spinning. Tried on chrome, tried on my phone. How am I meant to send it back?
RR- | A refund of {amt} was promised within 48 hours [by your agent on chat|when I rang]. That was [9|10|12] days ago.
RR- | I returned a full order worth {amt} and only got refunded for 3 of the 5 items. The other 2 are apparently 'not located'.
RR-,DL- | 28 day returns but you count it from the ORDER date not the delivery date, so I had [6|5|8] days to return because delivery took nearly 3 weeks.
RR- | The refund went back to a card I'd cancelled. My bank says they can't do anything about it so you need to sort this out.
RR- | My return was signed for at your warehouse on {date}, I can see it on the tracking, so why does my account still say 'awaiting return'?
RR- | Do you actually ever refund anyone or is it just a black hole you send parcels into
RR- | A restocking fee?? [For a pair of jeans?|On a £30 top?|Since when?]
RR-,PQ- | Sent back the coat because the zip broke on day two. Refund declined for 'signs of wear'. Yes, because I WORE it for 2 days before it broke.
RR- | Wanted to swap for a different colour but there's no exchange option, so I have to return, reorder and pay delivery again. [Ridiculous.|Madness.|Makes no sense.]
RR- | Took you {days} days to even acknowledge that the return had arrived.
RR-,CS- | your returns process is honestly the worst I've dealt with. [4 emails, 2 chats|3 emails and a phone call] and still no money.
RR-,CS- | No refund. No reply. No idea where my parcel is. Brilliant service [👏|well done|10/10]
RR- | I was told the refund would be issued once the courier collected the return. The courier never came. [Booked it twice.|Twice.]
RR- | A partial refund of {amt} for a {amt2} dress?? There's no explanation in the email at all.
RR- | The refund email says 'completed' but there's nothing in my account, and the bank says nothing is pending.
RR- | I really need this refund before my card bill is due, it was a {amt2} order and I'm a student.
RR- | Return rejected as 'not our item'. It literally has your label sewn into it.
RR- | You refunded the wrong item. You refunded the £8 socks and kept the money for the [£65 boots|£72 coat|£49 jeans].
RR- | Returned in store and was told the refund would show in 3 days. [A fortnight|Two weeks|Ten days] later, nothing.
RR- | Why are returns only free for Premier members now? They were free for everyone in the summer.
RR- | It's now been a month since you received my return. A MONTH.
RR- | The prepaid return label you emailed is for the wrong country. [I'm in Ireland.|I live in Dublin.]
RR- | I don't own a printer, nobody does anymore. Why can't I get a QR code for the return like every other shop?
RR- | still no refund. day [19|23|26].
RR- | Refund of {amt} 'issued' on {date}. Nothing. My bank has nothing incoming either.
RR- | Return was received 2 weeks ago and I keep getting emails asking me to 'complete my return'. It's completed. You have it.
DL- | Ordered on {weekday} with next day delivery (paid £4.99 for it) and it [arrived|turned up] {days2} days later.
DL- | Tracking has said 'out for delivery' since [yesterday morning|Tuesday|8am yesterday]. Nothing came.
DL- | The parcel is marked as delivered but it's not here. Not with the neighbours, not behind the bins, not anywhere.
DL- | The courier left my parcel on the doorstep in the pouring rain, everything inside was soaked.
DL- | Where is my order?? {order}. [Nearly two weeks now.|It's been 12 days.|Ordered over a week ago.]
DL- | The delivery photo shows a door that isn't mine. Someone else has my {item}.
DL- | Your courier ({courier}) is a joke. Third failed delivery, apparently 'no one home'. I was home. All day.
DL- | I needed the dress for a wedding on Saturday and paid for express. It turned up on Monday. The wedding's over.
DL- | Estimated delivery keeps moving. First it was the 4th, then the 7th, now it just says 'soon'.
DL- | The order was sent from overseas without any warning and now {courier} want {amt} in customs before they'll deliver it. Nothing at checkout said that.
DL- | The tracking number doesn't work on the {courier} website, it just says 'not found'.
DL- | My parcel has been 'in transit' at the same depot for [6|7|five] days.
DL- | The driver threw the parcel over my side gate. Found it next to the bins two days later.
DL- | I paid for nominated day delivery on Friday. It came on Tuesday. I want the delivery fee back.
DL-,OA- | Half my order turned up, the other half just says 'no tracking information'.
DL- | it says delivered to a safe place. which safe place?? the shed is locked and the porch is empty
DL- | It was delivered to a parcel locker 4 miles away without asking me. I don't drive.
DL-,CS- | Never received my order. The courier says it was delivered, you say speak to the courier, the courier says speak to you.
DL- | Ordered on the 1st, it's now the 15th. No updates, no emails, nothing.
DL- | Click and collect order wasn't at the store when I went to pick it up, even though I'd had the 'ready to collect' email.
DL- | The driver refused to bring it up to my 3rd floor flat and just left it in the main entrance for anyone to take.
DL- | Shipping to Ireland took 3 weeks and cost €12. Never again.
DL- | Don't advertise 2-3 day delivery when it's clearly 7-10.
DL- | the delivery window was 7am - 9pm. thanks, really narrows it down 🙃
DL- | Got a text saying my parcel was delivered at 14:02. I was literally standing at the front door at 14:02.
DL- | My order has been 'preparing for dispatch' for {days2} days. What's taking so long?
DL- | The parcel was returned to sender after ONE failed attempt and nobody even left a card.
DL-,OA- | Package arrived ripped open and the {item} was missing.
DL- | Second order in a row that's arrived late. I'm starting to think the delivery estimate is just a random number generator.
DL- | You switched couriers without telling me and now the tracking link is useless.
DL- | {courier} have 'lost' my parcel. Apparently I have to wait 10 working days before you'll do anything.
DL- | where is my parcel
DL- | Paid £6.95 for express and it went standard. What did I pay for?
SZ- | Ordered my usual {size} in the {item} and it's massive. I'm swimming in it.
SZ- | The size guide says a 12 is a 92cm bust. This measures 86. Does anyone check these?
SZ- | The jeans say 30 waist but they're more like a 28. Couldn't even get them over my hips.
SZ- | Your sizing is all over the place. Size 10 in one dress fits fine, size 10 in another and I can't do the zip up.
SZ- | The {item} came up really small, at least one size smaller than normal UK sizing [I'd say|honestly].
SZ- | The sleeves on the {item} are ridiculously long, they come past my fingertips and I'm 5ft 9.
SZ- | Why doesn't anyone mention this style runs small?? Would have saved me a return.
SZ- | The 'oversized fit' hoodie is not oversized. It's just a normal hoodie that's tight on the arms.
SZ- | I'm a size 8 everywhere else and your 8 is skin tight on the thighs. Ordered 3 pairs, all going back.
SZ- | Trainers in a 7 feel like a 6. Toes completely crushed.
SZ- | inside leg on the 'regular' length is 34 inches, that is long not regular
SZ- | The petite range isn't petite at all. The hem dragged on the floor.
SZ- | Why are your kids sizes so off? The age 7-8 fitted my [4|5] year old.
SZ- | Bought the same {item} in two colours, same size, completely different fit. The black one is tight and the green one is baggy.
SZ- | The model is apparently 5ft10 and wearing a size S, so how is the dress mini on her and midi on me 😂
SZ- | The bra sizing is way off, the 34C fits like a 32B.
SZ- | The shoulders on the blazer are so narrow I can't lift my arms. A size 14 should not fit like this.
SZ- | Third time ordering a size up based on the reviews and third time it's too big. I give up.
SZ- | The waist is fine but the legs are cut for someone with no calves at all.
SZ- | Ordered an L for my husband who is always an L. Couldn't get it over his shoulders.
SZ- | Why is a UK 12 in your dresses smaller than a UK 10 in your tops?
PQ- | The {item} pilled after one wash. I followed the care label exactly.
PQ- | Stitching is already coming apart on the side seam and I've worn it twice.
PQ- | The colour is nothing like the photos. The 'sage green' is basically grey.
PQ- | The fabric is see-through. Like genuinely, you can see my underwear in daylight.
PQ- | The zip broke the first time I wore it. For {amt2} I expected better.
PQ- | The dye ran in the wash and turned my white bedding pink. Washed at 30 as instructed.
PQ- | the 'leather' boots are clearly plastic, they're peeling at the toe after 2 weeks
PQ- | There was a hole under the arm straight out of the packet.
PQ- | Smells really strongly of chemicals, even after 2 washes.
PQ- | Quality has really gone downhill. I used to love your knitwear, now it feels like it'll fall apart.
PQ- | A button fell off the cardigan before I'd even taken it off the hanger lol
PQ- | The print on the t-shirt cracked after the first wash.
PQ- | The sole came away from the trainer after a month. These were meant to be 'premium'.
PQ- | Shrunk two sizes in a 30 degree wash. It now fits my 10 year old.
PQ- | The material feels cheap and scratchy, nothing like the 'soft cotton blend' in the description.
PQ- | The strap snapped on the dress at a wedding. Mortifying.
PQ- | The 'wool coat' is 20% wool and 80% polyester. That is not a wool coat.
PQ- | The gold hardware on the bag went green within a week.
PQ- | The lining in the jacket has ripped where the pocket is. Really poor construction.
PQ- | The {item} arrived with a stain on the front, foundation by the look of it. Has this been worn and sent back by someone else?
PQ- | Both earrings in the set had a stone missing.
PQ- | The elastic in the waistband has already gone wavy after a few washes.
CS- | I've been waiting [5|6|7] days for a reply to my email.
CS- | The live chat agent just copy pasted the returns policy at me and ended the chat.
CS- | Nobody answers the phone. I've tried at 9am, at lunch and at 4pm, it just rings out.
CS- | Your bot keeps asking me to 'rephrase my question'. I need a HUMAN.
CS- | I get told something different by every person I speak to.
CS- | {agent} on chat promised me a call back within 24 hours. That was Thursday.
CS- | Absolutely appalling customer service. Rude, dismissive and no help whatsoever.
CS- | Every reply I get is a template that doesn't address what I actually asked.
CS- | The ticket keeps getting closed as 'solved' when nothing has been solved.
CS- | I asked to speak to a manager and was told there 'isn't one available'. For a whole company?
CS- | why is there no phone number on your website. you're a multi million pound company
CS- | The agent was quite condescending and implied I was lying about the damage.
CS- | Your Instagram DMs reply faster than your email support. Says it all really.
CS- | I have now explained this whole situation 4 times to 4 different people.
CS-,WEB- | The 'contact us' form errors when you attach a photo, so I can't even send you the proof you asked for.
CS- | Got a reply that read like it was put through google translate, it made no sense at all.
CS- | Was cut off twice on live chat while I was still waiting in the queue.
CS- | I emailed on {date} and got nothing back. Hello???
WEB- | The checkout keeps crashing at the payment page. Tried [4|5] times.
WEB- | The app logs me out every time I switch to another app and empties my basket too.
WEB- | The filters don't work. I select size 12 and it still shows me everything in 6s and 8s.
WEB-,STK- | The website says 'in stock' and then at checkout it's suddenly 'sold out'.
WEB-,PRO- | The promo code box has disappeared from the checkout??
WEB- | Address autofill put my house number in the wrong field and now the order is going to the wrong address.
WEB- | Couldn't create an account, the verification email never arrives.
WEB- | The site is painfully slow on mobile, images take forever to load.
WEB-,PAY- | The order confirmation page showed an error but I was charged anyway. Did the order go through or not?
WEB- | My wishlist keeps clearing itself.
WEB- | The search is useless, typing 'black dress' shows me socks.
WEB- | The new website layout is so confusing, I can't find my order history anywhere.
WEB- | It keeps saying my postcode is invalid. It's a real postcode, I've lived here 8 years.
WEB- | The password reset link had expired before it even arrived in my inbox.
WEB- | App crashes every time I open the basket. iPhone 13, latest update.
PAY- | Charged twice for order {order}. Two transactions of {amt} on my statement.
PAY- | Klarna disappeared as a payment option at checkout even though it's advertised on the product page.
PAY- | PayPal keeps failing at the very last step and I've checked, there is nothing wrong with my PayPal.
PAY- | Payment taken but no order confirmation and nothing in my account.
PAY- | My card was declined 3 times but my bank says there's no issue and they didn't block anything.
PAY- | My gift card balance shows £0 but I've never used it. It had {amt} on it.
PAY-,STK- | You took payment for a backorder that won't ship for 6 weeks. Charge me when it ships, not now.
PAY- | Apple Pay hasn't worked on the app for weeks now.
PAY- | The order was cancelled but the pending payment of {amt} is still sitting on my account 10 days later.
PAY- | Why was I charged in euros? I'm in the UK and now my bank has added a foreign transaction fee.
PAY- | Clearpay took my first instalment but the order shows as 'payment failed'.
OA- | Ordered a black {item} and got a navy one.
OA- | Wrong item entirely, I ordered a {item} and got a men's shirt.
OA- | The order says 3 items and there are only 2 in the bag. The {item} is missing.
OA- | I received someone else's order, the name and address on the slip aren't mine.
OA- | You sent a size 14 instead of a 10.
OA- | Got two left shoes. Two. Left. Shoes.
OA- | The packing slip says the belt is included. There is no belt.
OA- | Ordered the 5 pack and got a single pair.
OA- | Got the right dress in completely the wrong colour, I ordered rust and got bright pink.
PRO- | Your email said 30% off everything but half the stuff is excluded at checkout.
PRO- | The code {code} says it's invalid. It came from your own email this morning.
PRO- | Bought a jumper for {amt} and a day later it's 40% off. Can I get the difference back?
PRO- | Student discount doesn't apply to sale items? That isn't stated anywhere.
PRO- | 'Up to 70% off' - I found about 5 things at 70%, everything else was 10-20%. Very misleading.
PRO- | The welcome discount never arrived after I signed up to the newsletter.
PRO- | My loyalty points expired without any warning email. I had over 2,000 points.
PRO- | The 'free gift with orders over £50' never came with my order.
PRO- | Black Friday 'deals' were higher than the price the week before. I checked.
PRO- | Code {code} worked in the basket then vanished at payment.
STK- | Everything in my size is permanently out of stock.
STK- | Got the back in stock email, clicked it 2 minutes later and it's sold out again.
STK- | My order was cancelled 3 days later because the item was 'unavailable'. Why let me buy it then?
STK- | I've been waiting for the {item} in {size} to come back for 2 months.
STK- | The pre-order said 'late October', now it says December.
STK- | There's only 6 and 18 left in literally everything I want. Every time.
PKG- | So much plastic for one t-shirt. Three bags inside a bag.
PKG- | The box was crushed and the shoes inside are creased.
PKG- | A huge box for a pair of socks. Seriously?
PKG- | The packaging arrived torn and taped back together by the courier.
PKG- | The 'recyclable' mailer bag says 'not currently recycled' on the bag itself.
RR~ | [How long do refunds usually take|Roughly how long does a refund take] to show once you've received the return?
RR~ | Can I return [an item I bought in the sale|a sale item|the {item}] to a store, or does it have to go back by post?
RR~ | I've been refunded twice for the same return ({order}). Letting you know so you can take one of them back.
RR~ | Is it possible to exchange the {item} for a [different size|{size}] instead of getting a refund?
RR~ | What's the return window for items bought as [gifts|Christmas presents]?[ Mine was bought for my sister.|]
RR~ | I lost the returns slip, do I need it or can I just write my order number on the parcel?
RR~ | Can I return items from one order in two separate parcels?[ One of them is still at my mum's.|]
RR~ | Just checking you've received my return, [tracking says it was delivered on {date}|{courier} say it was dropped off on {date}].
RR~ | Do I need to send back the free gift if I return the dress?
RR~ | Can I return something I've washed once if it turns out to be faulty?
RR~ | Is the returns address on the website still correct? It's different to the one printed on my slip.
RR~ | If I return one item from a multibuy do I get refunded the full price of that item or the discounted price?
RR~ | Hi, I want to return {order} but I'm abroad until the 25th, will that still be accepted?
RR~ | Do you refund the original delivery charge if I send everything back?
DL~ | Do you deliver to [Jersey|Guernsey|the Isle of Man]? I couldn't see it in the dropdown.
DL~ | Can I change the delivery address on {order}? It hasn't been dispatched yet[ and I've just realised it's going to my old flat|].
DL~ | What time is the cut off for next day delivery[ on a Friday|]?
DL~ | Is it possible to add a delivery note? I'm in a flat and the buzzer [doesn't work|is broken].
DL~ | Which courier will my order come with?[ I need to arrange a safe place.|]
DL~ | Could you hold my parcel until the 20th? I'm away until then.
DL~ | Do you ship to the [US|States|Canada], and roughly how long does it take?
DL~ | Suggestion: let us choose a delivery day at checkout, I'm out most weekdays.
DL~ | Will my order arrive before {weekday}? I need it for [an event|a christening|a job interview].
DL~ | Does express delivery include Saturdays?
DL~ | Can I collect my order from the Bluewater store instead of having it delivered?
DL~ | My tracking says 'awaiting collection from depot', does that mean I need to go and get it?
SZ~ | What size would you recommend in the {item}? I'm usually a 12 but in between sizes on the hips.
SZ~ | Does the {item} come up true to size[ or should I size down|]?
SZ~ | Is the {item} available in tall?
SZ~ | Could you tell me the length of the midi dress in a size 10? It isn't listed on the page.
SZ~ | Do you have a size guide for shoes in EU sizes?
SZ~ | Will you be extending the plus size range? Would love more options in 22-24.
SZ~ | What's the inside leg on the 30 short?
SZ~ | Is the {item} meant to be fitted or relaxed? The photos make it hard to tell.
SZ~ | My son is 11 but tall for his age, would the 12-13 or the 13-14 be better in the puffer?
SZ~ | Hi, how wide are the trainers? I've got quite wide feet and usually go up half a size.
SZ~ | Are the chest measurements on the size guide body measurements or garment measurements?
PQ~ | Is the {item} machine washable or dry clean only?
PQ~ | What is the {item} made of? The page doesn't list the fabric composition.
PQ~ | Is the leather on the Ava boots real or faux?
PQ~ | Are the earrings nickel free? I react to most cheap metals.
CS~ | Can I get a copy of the transcript from my chat yesterday?
CS~ | What are your customer service opening hours[ at the weekend|]?
CS~ | Is there a phone number I can call rather than emailing?
WEB~ | How do I delete my account?
WEB~ | Is there a way to save my card details in the app?
WEB~ | Suggestion - it would be great if the app had a dark mode.
WEB~ | How do I update the email address on my account?[ I've changed jobs.|]
WEB~ | It would be really useful if the filters remembered my size between visits.
WEB~ | Can I merge two accounts? I accidentally made a second one with my work email.
PAY~ | Do you accept Clearpay?
PAY~ | Can I pay with two gift cards on one order?
PAY~ | When will I be charged for a pre-order, now or when it's dispatched?
PAY~ | Can I get a VAT receipt for order {order}?[ It's for work.|]
PAY~ | Can I add more money to an existing gift card?
PAY~ | Hi, I see a pending charge of {amt} from you but my order total was {amt2}. Is that just a pre-authorisation?
PRO~ | Do you offer a student discount?[ I'm at Leeds uni.|]
PRO~ | Will there be a Black Friday sale this year?
PRO~ | Can I use two discount codes on one order?
PRO~ | Is the 20% off code valid on sale items?
PRO~ | When does the {code} code expire?
PRO~ | Do you price match if something goes on sale within a week of buying?
PRO~ | Do you do an NHS discount?
STK~ | Will the {item} be restocked in {size}?
STK~ | Are you getting any more of the brown suede boots in?
STK~ | Is the green colourway being discontinued?
STK~ | Any idea when the 'coming soon' knitwear will actually be available?
OA~ | My order shows 4 items but the confirmation email lists 3. Is that right?
PKG~ | Can you ship without the gift box? Trying to cut down on waste.
PKG~ | Do you offer gift wrapping?
CS+ | Just wanted to say thank you to {agent} who helped me on [chat|the phone] today. Sorted everything in [minutes|no time].
CS+ | Really appreciate how quickly you replied and sorted the issue. Great service!
CS+ | {agent} was so lovely on the phone, nothing was too much trouble.
CS+ | Thank you for resolving this so fast, I honestly expected a battle.
CS+ | Credit where it's due, your team handled my complaint [brilliantly|really well].
CS+,RR+ | Thanks so much for the quick refund and the discount code, it's very much appreciated.
CS+ | Best customer service I've had from an online shop in ages.
CS+ | Thank you for being so understanding about the mix up with my order.
CS+ | {agent} went above and beyond, please pass on my thanks.
CS+ | Thanks for getting back to me on a Sunday, wasn't expecting that!
CS+ | Thank you, that's all sorted now. You've been really helpful.
CS+ | I was dreading contacting you after my last experience but {agent} was brilliant. Thank you.
CS+ | Quick reply, problem fixed, no fuss. That's all anyone wants really!
CS+ | Massive thanks to the team on Instagram who sorted my order out when I was panicking about it arriving in time.
DL+ | Ordered at [9pm|10pm|half 8] and it arrived [at 10am|before lunch] the next morning. Impressive.
DL+ | Delivery was super quick, thank you!
DL+ | Love that you text a 1 hour delivery window, makes life so much easier.
DL+ | The parcel arrived a day early, perfect timing for my holiday.
DL+ | The driver was really friendly and even waited while I found my keys.
DL+ | Click and collect was ready in 2 hours, so handy.
PQ+ | The {item} is gorgeous, better quality than I expected for the price.
PQ+ | Absolutely love the dress, the fabric is beautiful.
PQ+ | I bought the {item} last winter and it still looks brand new. Just ordered another colour.
PQ+ | The quality is fantastic, really soft, heavy cotton.
PQ+ | The colour is exactly like the photos, which never happens!
PQ+ | Wore the boots all weekend at a festival and they still look perfect.
PQ+ | Been washing the {item} every week since spring and it hasn't faded at all.
PQ+ | The stitching and buttons on the coat feel really high end, you'd never guess the price.
SZ+ | The size guide was spot on, it fits perfectly.
SZ+ | Finally jeans that fit my waist AND my hips. Thank you!
SZ+ | Fits like a glove, true to size.
SZ+ | The tall range is a game changer for me, sleeves that actually reach my wrists!
SZ+ | Took your advice and sized down in the {item}, perfect fit.
RR+ | The return was so easy and the refund was back on my card in 2 days.
RR+ | Thanks for processing my refund so quickly.
RR+ | Being able to return in store made it so easy.
RR+ | Swapped the {item} for a bigger size with no hassle at all, thank you.
WEB+ | The new app is really easy to use.
WEB+ | Love the 'complete the look' feature on the website.
PKG+ | Love the new paper packaging, so much better than plastic.
PKG+ | Beautiful packaging, it felt like opening a present.
PRO+ | Thank you for the birthday discount, such a nice touch!
STK+ | So happy the {item} came back in stock in my size!
PAY+ | Having Clearpay at checkout was really handy, thanks.
"""

# --------------------------------------------------------------------------------------
# Hand-written full tickets (used once each, verbatim apart from formatting/signature).
# --------------------------------------------------------------------------------------
FULL = [
    ("DL-,CS-", "I ordered a coat on the 28th of August for my daughter who was starting uni on the 12th. Paid for express. "
     "The tracking said it was with DPD, then 'returned to depot', then nothing for a week.\n\nI've contacted you three times "
     "through the form and once on Instagram and the only reply I've had is to 'allow 48 hours for the courier to investigate'. "
     "She's now gone to uni without a coat and it's raining every day in Manchester. I'd like the delivery charge refunded at the very least."),
    ("SZ-,RR-,CS-", "So I bought the Tilly wide leg trousers in a 12 and a 14 because the reviews said they come up small. Both were huge, "
     "the 12 was more like a 16. Sent both back, got a refund for the 14 but not the 12. Your chat person said they could only see one item "
     "in the return. They were in the same bag!! I have a photo I took before sealing it. Please can someone actually look at this properly."),
    ("PQ+,DL+", "Just a quick note to say the linen shirt dress I ordered is absolutely beautiful, it's even nicer in person. "
     "It arrived the day after I ordered too. Had loads of compliments already. Thank you!"),
    ("PAY-,WEB-,CS-", "Tried to place an order 3 times last night and each time the page froze after I put my card details in. "
     "This morning I have 3 pending payments of £86.40 and no order confirmation. Your phone line tells me to use live chat, "
     "live chat says the wait is 45 minutes. I just want to know whether I've actually ordered anything and get the other two payments released."),
    ("RR-", "so i returned 4 items back in august and only got 2 refunded and when i asked about it i was told it takes up to 14 days "
     "which is fine but its been 5 weeks and now the returns page doesnt even show my return at all its like it never existed. "
     "i have the drop off receipt from the post office. the total missing is £57"),
    ("OA-,PKG-", "The bag arrived split open with half my stuff hanging out of it, the courier had stuck a bit of tape over the hole. "
     "The jumper I ordered was in there but the jeans weren't, and instead there's a kids t-shirt that isn't even from my order."),
    ("PRO-", "I signed up to the newsletter specifically for the 15% off first order code and it never came. Checked spam, checked promotions. "
     "I've placed the order anyway because the dress was selling out - can the 15% be applied retrospectively? Order 2219843."),
    ("STK~,SZ~", "Hi, I'm after the black satin slip dress in a size 16 but it's only showing low stock in a 14. Will the 16 be coming back? "
     "And does it come up roomy? I'm a 16 on top but more of a 14 on the bottom."),
    ("CS+,RR+", "I just wanted to say a huge thank you to Megan who dealt with my complaint about the faulty boots. She refunded me straight away "
     "without making me send them back first and was so friendly about it. That's how you keep customers!"),
    ("DL-,PQ-,RR-", "Where do I start. The order took 11 days to arrive. When it finally came the white trainers had a black scuff right across "
     "the toe, so I booked a return. The courier never came to collect it so I dropped it at a shop instead, that was 3 weeks ago and still "
     "no refund. I've spent more time chasing this order than wearing anything from it."),
    ("WEB-", "your new app update has broken the size filter completely. I select 10 and get every size, then when I click into a product it says "
     "'size 10 unavailable'. Why show it to me then? Also the app crashes when I open my basket on an iPhone 13, iOS 18.1."),
    ("SZ+,PQ-", "The fit of the jeans is genuinely perfect, finally a brand that gets the waist to hip ratio right. However after 3 washes the black "
     "has faded to a sort of charcoal and the inner thigh is already going bobbly. For £55 I expected them to last more than a month."),
    ("DL+,PKG-", "Delivery was super fast, no complaints there, but why on earth is one pair of socks sent in a box big enough for boots, "
     "wrapped in two layers of plastic? Not great for a brand that goes on about sustainability."),
    ("PAY-,RR-", "You charged my Klarna account for an order I returned in full. Klarna says the merchant hasn't reported a return. "
     "Now I'm getting payment reminders for £112 for clothes you've had back since September 4th. Please update Klarna ASAP before this affects my credit."),
    ("CS-", "This is the 6th time I've emailed. SIXTH. Does anyone actually work there?"),
    ("STK-,PRO-", "Waited all week for the sale to start at 8am and literally everything on my wishlist was gone in my size by 8:05. "
     "Pretty sure half of it was never in stock to begin with. Feels like the sale is just a marketing trick."),
    ("RR~", "Hello, I'd like to return the blue maxi dress from order 2208761, it's too long for me. The returns page only gives me the option "
     "of a paid courier collection, can I take it to a Post Office instead? Thank you."),
    ("DL-", "My parcel has been sat at the Hinckley hub since Saturday and it's now Thursday. DPD say it hasn't been released by you yet "
     "so they can't do anything. It's a birthday present and the birthday was yesterday."),
    ("CS+,DL-", "The lady I spoke to on the phone (Jas?) was lovely and really apologetic so I don't blame her at all, but this is the "
     "second order in a month that's 'gone missing' with your courier and I'm losing patience."),
    ("PQ-,RR~", "Hi, the heel on one of the block heel sandals has come loose after wearing them twice, to a wedding and a dinner. "
     "I know it's past 28 days but surely this is a manufacturing fault? What are my options? I have photos."),
    ("SZ-,WEB~", "The size guide on the website says measure 'across the chest' but doesn't say if that's flat or all the way round, "
     "so I guessed wrong and the shirt is way too small. Maybe make the guide clearer? Now I have to send it back."),
    ("PQ+,PRO+", "Got the cashmere jumper in the sale with the extra 20% off and honestly couldn't be happier. It's so soft and the colour "
     "is exactly like the photos. Bargain of the year!"),
    ("OA-,CS-,STK-", "I received a size 8 instead of the 12 I ordered. Chat told me to return it and reorder, but the 12 is now sold out. "
     "So I've lost the item because of YOUR mistake. Not even an apology, just a link to the returns page."),
    ("PRO-,WEB-", "The discount code applies in the basket (shows -£14.80) but then disappears when you get to the payment page and you're "
     "charged full price. Happened to me on order 2201557 and my friend says the same happened to her. You owe me £14.80."),
    ("DL~", "Hi there, my order says it's been delivered to my local Collect+ point but I haven't had the collection code text. "
     "Do I need it to pick up or will ID do? Thanks"),
    ("PQ-,CS+", "The zip on my parka broke in the first week (not impressed), but your team sent a replacement before I'd even posted "
     "the old one back, which was great. Replacement is fine so far."),
    ("PAY~", "Hi can I change the payment method on an order I placed this morning? I used my debit card but meant to use my gift card "
     "which has £50 on it. Order 2224410."),
    ("SZ-,PQ-,RR-", "I'm honestly so fed up. Ordered the Harper blazer in a 10 (my usual) and the sleeves are about 2 inches too long and "
     "the shoulders are huge, it looks like I borrowed it from my dad. The lining was also already ripped inside the pocket. "
     "Went to return it and your portal wants to charge me £2.99 because it's 'not faulty', even though it obviously is. Sort it out."),
    ("DL-,CS-", "Still nothing. It's been another 5 days since this email and the tracking hasn't moved.\n\n"
     "On Tue, 15 Sep 2026 at 10:12, Marlow Lane Customer Care <help@marlowlane.co.uk> wrote:\n"
     "> Hi Laura,\n> Thanks for getting in touch. We've raised an investigation with the courier and will update you within 48 hours.\n"
     "> Kind regards,\n> Dan"),
    ("STK+", "THE CORD JACKET IS BACK IN STOCK!!! been waiting since march, ordered 2 colours 😍 please never discontinue it"),
]

NOISE = [
    ("Automatic reply: Your order has been dispatched",
     "Thank you for your email. I am currently out of the office with limited access to email and will return on Monday 21st September. "
     "For anything urgent please contact my colleague on 01632 960412."),
    ("Chat with Visitor 48213", "Chat started: 14:02\nChat ended: 14:05\nVisitor left the chat before an agent joined."),
    ("test", "test"),
    ("Missed call", "N/A"),
    ("Missed call", "Missed call from +44 7700 900218. Duration 0:00. No voicemail left."),
    ("Grow your store traffic 300%",
     "Hi, We are a digital marketing agency offering SEO and link-building packages that can take your store to page one of Google in "
     "30 days. Reply YES for a free audit."),
    ("Re: refund", "This ticket was merged into ticket #48877."),
    ("Delivery Status Notification (Failure)",
     "Delivery to the following recipient failed permanently:\n\n    returns@marlowlane.co.uk\n\n"
     "The recipient server did not accept our requests to connect."),
    ("(no subject)", "[Attachment: IMG_4471.jpg]"),
    ("Invoice 2026-0912", "Please see attached."),
    ("Collab?", "Hiii! I'm a fashion creator with 12k followers on TikTok and would love to work together on a gifted collab. "
     "Let me know if you're interested x"),
    ("Your return has been received", "This message was sent from an unmonitored mailbox. Please do not reply."),
    ("Out of office", "I'm away until 2 October. Messages will not be forwarded."),
    ("Chat with Visitor 50117", "Chat started: 19:41\nChat ended: 19:41\nNo messages."),
    ("(no subject)", "."),
    ("Voicemail from 07700 900771", "Voicemail transcription unavailable."),
    ("Q4 rate card", "Hi Marlow Lane team,\n\nPlease find attached our updated rate card for Q4 parcel collections.\n\n"
     "Regards,\nAccount Management\nParcelwise Ltd"),
    ("help", "asdfgh"),
    ("unsubscribe", "Unsubscribe"),
    ("Your request has been received",
     "Thanks for contacting Marlow Lane! Your ticket number is 48302. We'll be in touch within 2 working days."),
]

# --------------------------------------------------------------------------------------
# Slot values and wrappers
# --------------------------------------------------------------------------------------
ITEMS = ["linen midi dress", "black skinny jeans", "oversized hoodie", "wool blend coat", "white trainers", "satin slip skirt",
         "cable knit jumper", "denim jacket", "wrap dress", "chelsea boots", "puffer jacket", "cargo trousers", "ribbed bodysuit",
         "leather look trousers", "floral maxi dress", "cropped cardigan", "straight leg jeans", "teddy fleece", "pleated skirt",
         "trench coat", "polo shirt", "joggers", "block heel sandals", "jumpsuit", "faux fur coat", "tailored blazer", "bikini set",
         "mom jeans", "shirt dress", "corduroy jacket"]
SIZES = ["size 10", "size 12", "a 14", "an 8", "a 16", "a medium", "a small", "a large", "an XL", "a 6", "size 18"]
AMTS = ["£24.99", "£39.50", "£45", "£62.98", "£18", "£29.99", "£54.00", "£35", "£27.50", "£41.97", "£19.99", "£68"]
AMTS2 = ["£86.40", "£112", "£135", "£79.99", "£95", "£148.50", "£72", "£120", "£99.99", "£164"]
COURIERS = ["Evri", "DPD", "Royal Mail", "Yodel", "DHL", "InPost"]
AGENTS = ["Megan", "Jas", "Tom", "Aisha", "Callum", "Priya", "Dan", "Sophie", "Kieran", "Lily", "Ben", "Hannah"]
CODES_PROMO = ["AUTUMN20", "WELCOME15", "SAVE10", "STUDENT15", "VIP25", "FLASH30", "OCT15"]
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
DATES = ["the 3rd", "2nd September", "Sept 9th", "14/09", "last Monday", "the 18th", "1 October", "the 22nd", "Friday",
         "5th Oct", "the 11th", "26/09"]
FIRST = ["Sarah", "Emma", "Laura", "Jess", "Chloe", "Hannah", "Amy", "Sophie", "Rachel", "Gemma", "Katie", "Lucy", "Megan",
         "Zara", "Priya", "Aisha", "Fatima", "Niamh", "Siobhan", "Olivia", "Ellie", "Holly", "Charlotte", "Becky", "Danielle",
         "Mark", "James", "Tom", "Ryan", "Daniel", "Josh", "Liam", "Adam", "Sam", "Chris", "Imran", "Oliver", "Jade", "Leanne",
         "Kirsty", "Nadia", "Mia", "Grace", "Abbie", "Tasha", "Rosie", "Yasmin", "Harriet", "Carol", "Linda", "Jo"]
LAST = ["Walsh", "Smith", "Patel", "Jones", "Taylor", "Brown", "Wilson", "Evans", "Thomas", "Roberts", "Khan", "Hughes",
        "Murphy", "O'Neill", "Clarke", "Wright", "Hall", "Green", "Ahmed", "Lewis", "Kelly", "Begum", "Morris", "Cooper",
        "Ward", "Price", "Reid", "Mitchell", "Doyle", "Bennett", "Fraser", "Carter", "Shaw", "Ali", "Hussain"]
DOMAINS = ["gmail.com", "gmail.com", "gmail.com", "hotmail.co.uk", "outlook.com", "yahoo.co.uk", "icloud.com", "live.co.uk",
           "btinternet.com"]

GREET = ["Hi,", "Hello,", "Hi there,", "Hey,", "Dear Sir/Madam,", "Hi team,", "Good morning,", "To whom it may concern,",
         "Hiya,", "Hello Marlow Lane,", "Hi guys,", "Afternoon,"]
OPENERS = ["Order {order}.", "Re order {order}:", "I placed an order on {date}.", "This is about my recent order ({order}).",
           "Writing about order {order}.", "Order number {order}", "Ref: {order}", "I'm a regular customer and"]
NEG_CLOSE = ["Please sort this out.", "Not happy.", "Can someone please get back to me.", "Very disappointed.",
             "I want this resolved today.", "Seriously considering never ordering again.", "This is the last time I order from you.",
             "Awaiting your reply.", "Please advise.", "Thanks in advance.", "Sort it out!!", "I'll be leaving a review on Trustpilot.",
             "Please help.", "What are you going to do about it?", "Really not good enough.", "I expect a full refund.",
             "Getting really frustrated now.", "Thanks", "Please can you look into this.", "Ridiculous."]
NEU_CLOSE = ["Thanks!", "Many thanks.", "Cheers", "Thank you in advance.", "Appreciate any help.", "Thanks so much", "Ta",
             "Thank you."]
POS_CLOSE = ["Thanks again!", "Will definitely be ordering again.", "Have a lovely day.", "x", "Keep it up!", "Thanks so much!",
             "Many thanks"]
NEG_EMOJI = [" 😡", " 🙄", " 😤", " 😩", " 😠", " 🤬", " 😒"]
POS_EMOJI = [" 😊", " ❤️", " 🙌", " 💕", " 😍", " 🥰", " 👍"]

SUBJECTS = {
    "RR": ["Refund not received", "Where is my refund?", "Return {order}", "Refund query", "Returns", "Return rejected??",
           "Still waiting for refund", "refund", "Return label not working", "Exchange request", "Return"],
    "DL": ["Where is my order", "WISMO {order}", "Order not arrived", "Parcel marked delivered but not received", "Late delivery",
           "Delivery", "Tracking not updating", "Missing parcel", "where is my parcel??", "Delivery question", "Order {order}"],
    "SZ": ["Sizing", "Size question", "Sizing issue", "Fit", "Size guide", "Too small", "Size advice"],
    "PQ": ["Faulty item", "Quality complaint", "Item damaged", "Poor quality", "Product question", "Faulty"],
    "CS": ["Complaint", "No response", "Customer service", "Still no reply", "Thank you!", "Compliment", "Feedback"],
    "WEB": ["Website problem", "App not working", "Checkout error", "Can't log in", "Account", "Website"],
    "PAY": ["Payment issue", "Charged twice", "Payment", "Klarna", "Gift card", "Payment query"],
    "OA": ["Wrong item received", "Missing item", "Incorrect order", "Item missing from order"],
    "PRO": ["Discount code", "Promo code not working", "Price adjustment", "Sale", "Student discount"],
    "STK": ["Restock?", "Out of stock", "Back in stock", "Order cancelled", "Stock"],
    "PKG": ["Packaging", "Damaged packaging", "Too much plastic", "Packaging feedback"],
}
TAGS = {"RR": "returns refund", "DL": "delivery wismo", "SZ": "sizing", "PQ": "quality faulty", "CS": "complaint",
        "WEB": "website", "PAY": "payments", "OA": "order_issue", "PRO": "promotions", "STK": "stock", "PKG": "packaging"}

NEG_W = {"RR": 27, "DL": 24, "SZ": 12, "PQ": 12, "CS": 8, "WEB": 6, "PAY": 5, "OA": 5, "PRO": 3, "STK": 1.0, "PKG": 1.0}
SEC_W = {"CS": 30, "RR": 15, "DL": 12, "PQ": 10, "SZ": 6, "WEB": 8, "PAY": 5, "OA": 5, "PRO": 4, "STK": 1, "PKG": 1.5}
NEU_W = {"RR": 16, "DL": 17, "SZ": 16, "PQ": 6, "CS": 5, "WEB": 9, "PAY": 8, "PRO": 9, "STK": 2, "OA": 2, "PKG": 2}
POS_W = {"CS": 30, "DL": 16, "PQ": 18, "SZ": 10, "RR": 12, "WEB": 4, "PKG": 3, "PRO": 3, "STK": 2, "PAY": 1}
MIX_POS_W = {"PQ": 30, "SZ": 20, "DL": 20, "CS": 25, "RR": 5, "WEB": 3, "PKG": 2}

KEEP_CAP = {"I", "I'm", "I've", "I'd", "I'll", "Klarna", "PayPal", "Apple", "Black", "Clearpay", "DPD", "Evri", "THE", "A",
            "Royal", "Yodel", "DHL", "InPost", "Megan", "Jas", "Tom", "Aisha", "Callum", "Priya", "Dan", "Sophie", "Kieran",
            "Lily", "Ben", "Hannah", "Instagram", "Premier", "Collect+", "Ava", "Harper", "Tilly"}


USES = {}
NEG_PRE = ["I've been a customer for [years|about 6 years|ages] and this is the first time I've had to complain.",
           "This is my second time contacting you about this.", "Bit of a long one, sorry.",
           "I ordered on {date}.", "So.", "Not happy at all.", "Right, here goes.", "I'm writing on behalf of my mum.",
           "I don't normally complain but", "Order {order}:", "Ugh.", "Third email about this now.",
           "I've just got home from work to this.", "Honestly can't believe I'm having to write this."]
NEG_POST = ["I've attached photos.", "This was meant to be a birthday present.", "I'm honestly so disappointed.",
            "Not the first time either.", "I've screenshotted everything.", "My order number is {order}.",
            "I spent {amt2} with you last month alone.", "Please don't just send me another template reply.",
            "It's really put me off ordering again.", "Can you at least tell me what's going on?",
            "My friend had exactly the same problem last month.", "I need an answer by {weekday}.",
            "Pretty shocking for a company your size.", "Really hope you can sort this."]
NEU_PRE = ["Quick question -", "Hi, just a quick one.", "Before I place my order:", "Bit of a random one but",
           "I couldn't find this on the FAQ page.", "Sorry if this has been asked before.", "Re {order}:"]
NEU_POST = ["I couldn't find the answer on your FAQs.", "Just want to check before I order.", "No rush!",
            "Thanks in advance for your help.", "It's for a present so want to get it right.",
            "Order number is {order} if you need it.", "Would be good to know."]
POS_PRE = ["I don't usually leave feedback but", "Just a quick message to say", "Not a complaint for once!",
           "Had to message -", "Hello! Nice email for a change:"]
POS_POST = ["Will be recommending you to friends.", "I've been shopping with you for years and this is why.",
            "Made my week!", "Please pass this on to the team.", "Already planning my next order."]


def pick_w(weights):
    keys = list(weights)
    return random.choices(keys, weights=[weights[k] for k in keys])[0]


def parse_codes(codes):
    out = []
    for c in codes.split(","):
        m = re.fullmatch(r"([A-Z]+)([-+~])", c.strip())
        assert m, c
        out.append((m.group(1), SENT[m.group(2)]))
    return out


def load_snippets():
    pools = {}
    for line in SNIPPETS.strip().splitlines():
        if not line.strip():
            continue
        codes, text = [p.strip() for p in line.split(" | ", 1)]
        labels = parse_codes(codes)
        key = (labels[0][0], labels[0][1])
        pools.setdefault(key, []).append({"text": text, "labels": labels})
    return pools


POOLS = load_snippets()
_queues = {}


def draw(code, sent, exclude=(), room=3):
    key = (code, sent)
    if key not in POOLS or code in exclude:
        return None
    ok = lambda sn: len(sn["labels"]) <= room and not ({c for c, _ in sn["labels"]} & set(exclude))  # noqa: E731
    q = _queues.get(key)
    if not q:
        q = POOLS[key][:]
        random.shuffle(q)
        _queues[key] = q
    for i, sn in enumerate(q):
        if ok(sn):
            return q.pop(i)
    # nothing compatible left in this cycle: borrow one from the full pool without resetting the cycle
    cands = [sn for sn in POOLS[key] if ok(sn)]
    return random.choice(cands) if cands else None


class Ctx:
    def __init__(self):
        n = random.randint(2190000, 2239999)
        self.vals = {
            "order": random.choice([f"#{n}", f"{n}", f"#{n}", f"MLN{n}"]),
            "item": random.choice(ITEMS),
            "size": random.choice(SIZES),
            "amt": random.choice(AMTS),
            "amt2": random.choice(AMTS2),
            "days": str(random.randint(9, 34)),
            "days2": str(random.randint(3, 9)),
            "date": random.choice(DATES),
            "weekday": random.choice(WEEKDAYS),
            "courier": random.choice(COURIERS),
            "agent": random.choice(AGENTS),
            "code": random.choice(CODES_PROMO),
        }

    def fill(self, s):
        while "[" in s:
            s = re.sub(r"\[([^\[\]]*)\]", lambda m: random.choice(m.group(1).split("|")), s)
        return re.sub(r"\{(\w+)\}", lambda m: self.vals[m.group(1)], s)


def join_pre(pre, body):
    return pre + " " + (body if pre[-1] in ".!?" else decap(body))


def decap(s):
    tok = s.split(" ", 1)[0]
    if tok.rstrip("'.,!?:") in KEEP_CAP or (len(tok) > 1 and tok[:2].isupper()):
        return s
    return s[0].lower() + s[1:]


def strip_end(s):
    return s.rstrip(" .!")


def typo(text, n):
    words = text.split(" ")
    idx = [i for i, w in enumerate(words) if re.fullmatch(r"[a-z]{5,}", w)]
    random.shuffle(idx)
    for i in idx[:n]:
        w = words[i]
        k = random.randint(1, len(w) - 3)
        op = random.random()
        if op < 0.4:
            w = w[:k] + w[k + 1] + w[k] + w[k + 2:]
        elif op < 0.75:
            w = w[:k] + w[k + 1:]
        else:
            w = w[:k] + w[k] + w[k:]
        words[i] = w
    return " ".join(words)


def compose():
    """Returns (body_text, labels[(code, sent)])."""
    ctx = Ctx()
    r = random.random()
    labels = []

    reused = []

    def add(sn):
        labels.extend(sn["labels"])
        USES[sn["text"]] = USES.get(sn["text"], 0) + 1
        reused.append(USES[sn["text"]] > 1)
        return ctx.fill(sn["text"])

    used = lambda: [c for c, _ in labels]  # noqa: E731
    if r < 0.575:  # negative
        kind = "negative"
        body = add(draw(pick_w(NEG_W), "negative"))
        if random.random() < 0.02 and len(labels) < 3:
            sn = None
            while sn is None:
                sn = draw(pick_w(SEC_W), "negative", used(), 3 - len(labels))
            conn = random.choice([" ", " Also, ", " And ", " On top of that, ", " Plus ", " To top it off, ", "\n\nAlso ",
                                  " And to make it worse, "])
            s2 = add(sn)
            body += conn + (s2 if conn in (" ",) else decap(s2))
        elif random.random() < 0.03:
            sn = None
            while sn is None:
                sn = draw(pick_w(NEU_W), "neutral", used(), 3 - len(labels))
            body += random.choice([" Also, ", "\n\nAlso ", " Separate question - "]) + decap(add(sn))
    elif r < 0.785:  # neutral
        kind = "neutral"
        body = add(draw(pick_w(NEU_W), "neutral"))
        if random.random() < 0.06:
            sn = None
            while sn is None:
                sn = draw(pick_w(NEU_W), "neutral", used(), 3 - len(labels))
            body += random.choice([" Also ", " And ", "\n\n"]) + decap(add(sn))
    elif r < 0.905:  # positive
        kind = "positive"
        body = add(draw(pick_w(POS_W), "positive"))
        if random.random() < 0.1:
            sn = None
            while sn is None:
                sn = draw(pick_w(POS_W), "positive", used(), 3 - len(labels))
            s2 = add(sn)
            body += random.choice([" ", " Also ", " And "]) + s2 if random.random() < 0.5 else " " + s2
    else:  # mixed
        kind = "mixed"
        pos = draw(pick_w(MIX_POS_W), "positive")
        neg = None
        while neg is None:
            neg = draw(pick_w(NEG_W), "negative", [c for c, _ in pos["labels"]])
        p, n = add(pos), add(neg)
        form = random.random()
        if form < 0.3:
            body = f"{strip_end(p)}, but {decap(n)}"
        elif form < 0.5:
            body = f"{p} However, {decap(n)}"
        elif form < 0.65:
            body = f"{p}\n\nOnly problem is {decap(n)}"
        elif form < 0.8:
            body = f"{p} But {n}"
        else:
            body = f"{n} {random.choice(['On the plus side, ', 'Saying that, ', 'In fairness, '])}{decap(p)}"
    # aspect-free context / follow-up sentences; always added when a snippet is being reused
    if any(reused) or random.random() < 0.3:
        if kind in ("negative", "mixed"):
            if kind == "negative" and random.random() < 0.5:
                body = join_pre(ctx.fill(random.choice(NEG_PRE)), body)
            else:
                body = body + " " + ctx.fill(random.choice(NEG_POST))
        elif kind == "neutral":
            if random.random() < 0.5:
                body = join_pre(ctx.fill(random.choice(NEU_PRE)), body)
            else:
                body = body + " " + ctx.fill(random.choice(NEU_POST))
        else:
            if random.random() < 0.5:
                body = join_pre(ctx.fill(random.choice(POS_PRE)), body)
            else:
                body = body + " " + ctx.fill(random.choice(POS_POST))
    return body, labels, kind, ctx


def overall_of(labels):
    s = {x for _, x in labels}
    if "positive" in s and "negative" in s:
        return "mixed"
    if "negative" in s:
        return "negative"
    if "positive" in s:
        return "positive"
    return "neutral"


def render(body, kind, ctx, first, last, full=False):
    """Wrap body in a realistic email/web-form shell and return the description cell."""
    style = random.random()
    if full and "\n> " in body:
        style = 0.6  # keep the quoted reply as plain multi-line
    if not full:
        if kind == "negative" and random.random() < 0.07:
            body = body.upper() if len(body) < 70 and random.random() < 0.3 else body + random.choice(NEG_EMOJI)
        elif kind == "positive" and random.random() < 0.3:
            body += random.choice(POS_EMOJI)
        if random.random() < 0.18:
            body = typo(body, random.choice([1, 1, 2]))
        if random.random() < 0.08:
            body = body.lower()
    paras = []
    starts_greeting = bool(re.match(r"(hi|hello|hey|dear)\b", body, re.I))
    if not starts_greeting and random.random() < (0.55 if style >= 0.4 else 0.3):
        paras.append(random.choice(GREET))
    if not full and random.random() < 0.18:
        op = ctx.fill(random.choice(OPENERS))
        if op.endswith(" and"):
            body = op + " " + decap(body)
        else:
            body = op + (" " if style < 0.4 else "\n\n") + body
    paras.append(body)
    close_p = {"negative": 0.45, "neutral": 0.5, "positive": 0.4, "mixed": 0.3}[kind]
    if random.random() < close_p:
        bank = {"negative": NEG_CLOSE, "neutral": NEU_CLOSE, "positive": POS_CLOSE, "mixed": NEU_CLOSE + NEG_CLOSE[:6]}[kind]
        paras.append(random.choice(bank))
    sig = None
    sr = random.random()
    if style >= 0.4:
        if sr < 0.18:
            sig = "Sent from my iPhone"
        elif sr < 0.24:
            sig = "Sent from my Samsung Galaxy smartphone."
        elif sr < 0.27:
            sig = "Get Outlook for Android"
        elif sr < 0.45:
            sig = random.choice([f"Kind regards,\n{first} {last}", f"Thanks\n{first}", f"{first}", f"Regards,\n{first} {last}",
                                 f"Many thanks,\n{first}", f"{first[0]}", f"{first} x"])
        elif sr < 0.48:
            sig = f"{first} {last}\nOperations Manager | Brightline Logistics\nM: 07700 900{random.randint(100, 999)}"
    elif sr < 0.15:
        sig = random.choice([f"- {first}", f"{first}", f"Thanks, {first}"])

    if style < 0.4:  # single-line web form
        txt = " ".join(p.replace("\n\n", " ").replace("\n", " ") for p in paras)
        if sig:
            txt += " " + sig
    elif style < 0.75:  # multi-line plain email
        txt = "\n\n".join(paras)
        if sig:
            txt += "\n\n" + sig
    else:  # simple HTML
        if sig:
            paras.append(sig)
        parts = []
        for p in paras:
            p = p.replace("\n\n", "</p><p>").replace("\n", "<br>")
            parts.append(p)
        if random.random() < 0.6:
            txt = "".join(f"<p>{p}</p>" for p in parts)
        else:
            txt = "<br><br>".join(parts).replace("</p><p>", "<br><br>")
            if random.random() < 0.5:
                txt = f"<div>{txt}</div>"
    return txt


def build():
    rows_spec = []
    for _ in range(N_GENERATED):
        body, labels, kind, ctx = compose()
        rows_spec.append(("gen", body, labels, kind, ctx))
    for codes, body in FULL:
        labels = parse_codes(codes)
        rows_spec.append(("full", body, labels, overall_of(labels), Ctx()))
    for subj, body in NOISE:
        rows_spec.append(("noise", body, [], "neutral", subj))
    random.shuffle(rows_spec)

    start = datetime(2026, 9, 1, 7, 0, 0)
    stamps = sorted(start + timedelta(seconds=random.randint(0, 60 * 86400 - 1)) for _ in rows_spec)
    rows, items = [], []
    tid = 48120
    seen_texts = set()
    for (src, body, labels, kind, extra), ts in zip(rows_spec, stamps):
        tid += random.choice([1, 1, 2, 3, 4, 7])
        first, last = random.choice(FIRST), random.choice(LAST)
        lastc = last.replace("'", "").lower()
        email = random.choice([f"{first.lower()}.{lastc}@", f"{first.lower()}{lastc}{random.randint(1, 99)}@",
                               f"{first[0].lower()}{lastc}@", f"{first.lower()}_{random.randint(80, 2005)}@"]) + random.choice(DOMAINS)
        if src == "noise":
            desc = body
            subject = extra
            tags = random.choice(["", "auto_reply", "spam", "chat_missed", "voicemail", "system"])
            status = random.choice(["closed", "solved", "closed"])
            if subj_is_vendor(subject):
                email = random.choice(["accounts@parcelwise.co.uk", "hello@rankboost-media.com", "invoices@brightline-logistics.com"])
            item = {"text": desc, "is_feedback": False, "aspects": [], "overall": "neutral"}
        else:
            ctx = extra
            desc = render(body, kind if src == "gen" else overall_of(labels), ctx, first, last, full=(src == "full"))
            if desc in seen_texts:
                desc = render(body, kind, ctx, first, last, full=(src == "full"))
            neg = [c for c, x in labels if x == "negative"]
            primary = neg[0] if (overall_of(labels) == "mixed" and neg) else labels[0][0]
            sbank = SUBJECTS[primary]
            if labels[0][1] == "positive" and primary not in ("CS",):
                sbank = sbank + ["Thank you", "Feedback", "Just wanted to say..."]
            subject = ctx.fill(random.choice(sbank))
            sr = random.random()
            if sr < 0.04:
                subject = "(no subject)"
            elif sr < 0.10:
                subject = "Contact form submission"
            elif sr < 0.22:
                subject = "Re: " + subject
            tag_codes = [c for c, _ in labels]
            if random.random() < 0.12:  # agents mis-tag sometimes
                tag_codes = [random.choice(list(TAGS))]
            tags = " ".join(dict.fromkeys(" ".join(TAGS[c] for c in tag_codes[:2]).split()))
            tags += " " + random.choice(["web_form", "email", "email", "chat", "social_instagram", "web_form"])
            if random.random() < 0.06:
                tags += " escalated"
            status = random.choices(["solved", "closed", "open", "pending", "new"], [48, 20, 16, 11, 5])[0]
            asp = [{"aspect": CODES[c], "sentiment": s} for c, s in labels]
            item = {"text": desc, "is_feedback": True, "aspects": asp, "overall": overall_of(labels)}
        seen_texts.add(desc)
        rows.append({"id": str(tid), "created_at": ts.strftime("%Y-%m-%dT%H:%M:%SZ"), "status": status,
                     "requester_email": email, "subject": subject, "description": desc, "tags": tags})
        items.append(item)

    with open(HERE / "input.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["id", "created_at", "status", "requester_email", "subject", "description", "tags"])
        w.writeheader()
        w.writerows(rows)

    out_items = [{"id": f"z{i:04d}", **it} for i, it in enumerate(items, start=1)]
    labels = {
        "dataset": "zendesk_csv",
        "domain": "fashion e-commerce store",
        "format": "Zendesk-style helpdesk ticket CSV export (description column holds the ticket body)",
        "input_file": "input.csv",
        "taxonomy": [{"aspect": a, "description": d} for a, d in TAXONOMY],
        "items": out_items,
    }
    (HERE / "labels.json").write_text(json.dumps(labels, indent=2, ensure_ascii=False), encoding="utf-8")
    return labels


def subj_is_vendor(s):
    return s in ("Q4 rate card", "Grow your store traffic 300%", "Invoice 2026-0912")


def near_dup_fraction(texts, thr=0.7):
    toks = [set(re.findall(r"[a-z0-9']+", re.sub(r"<[^>]+>", " ", t.lower()))) for t in texts]
    flagged = set()
    for i in range(len(toks)):
        a = toks[i]
        for j in range(i + 1, len(toks)):
            b = toks[j]
            sm, lg = sorted((len(a), len(b)))
            if not lg or sm / lg < thr:
                continue
            inter = len(a & b)
            if inter / (len(a) + len(b) - inter) >= thr:
                flagged |= {i, j}
    return len(flagged) / len(texts)


def verify(labels):
    with open(HERE / "input.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    items = labels["items"]
    assert len(rows) == len(items), (len(rows), len(items))
    for row, it in zip(rows, items):
        assert row["description"] == it["text"]
    fb = [it for it in items if it["is_feedback"]]
    n = len(fb)
    assert n == TARGET_FEEDBACK, n
    names = {t["aspect"] for t in labels["taxonomy"]}
    for it in fb:
        assert 1 <= len(it["aspects"]) <= 3, it
        assert all(a["aspect"] in names for a in it["aspects"])
        assert len({a["aspect"] for a in it["aspects"]}) == len(it["aspects"]), it
    asp = Counter(a["aspect"] for it in fb for a in it["aspects"])
    shares = {k: v / n for k, v in asp.items()}
    assert 0.18 <= max(shares.values()) <= 0.30, max(shares.values())
    assert sum(1 for v in shares.values() if v < 0.04) >= 2, shares
    overall = Counter(it["overall"] for it in fb)
    multi = sum(1 for it in fb if len(it["aspects"]) > 1) / n
    wc = [len(re.sub(r"<[^>]+>", " ", it["text"]).split()) for it in fb]
    nd = near_dup_fraction([it["text"] for it in fb])
    assert nd <= 0.10, nd
    html = sum(1 for it in fb if "<p>" in it["text"] or "<br>" in it["text"])
    ml = sum(1 for it in fb if "\n" in it["text"])
    iph = sum(1 for it in fb if "Sent from my" in it["text"])
    print(f"input.csv rows: {len(rows)}  feedback: {n}  noise: {len(items) - n}")
    print("Aspect counts (items mentioning):")
    for k, v in asp.most_common():
        sc = Counter(a["sentiment"] for it in fb for a in it["aspects"] if a["aspect"] == k)
        print(f"  {k:24s} {v:4d} ({v / n:5.1%})  pos={sc['positive']} neg={sc['negative']} neu={sc['neutral']}")
    print("Overall:", {k: f"{v} ({v / n:.1%})" for k, v in overall.most_common()})
    print(f"Multi-aspect: {multi:.1%}   words min/median/max: {min(wc)}/{sorted(wc)[n // 2]}/{max(wc)}   near-dup(J>=0.7): {nd:.1%}")
    print(f"HTML bodies: {html}  multi-line bodies: {ml}  'Sent from my ...': {iph}")


if __name__ == "__main__":
    verify(build())
