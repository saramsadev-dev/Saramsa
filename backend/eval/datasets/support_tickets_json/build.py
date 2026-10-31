"""Build the support_tickets_json evaluation dataset.

Domain: B2B project-management SaaS. Output: input.json (support-desk ticket export)
and labels.json (reference labels). Deterministic: run from this folder with
    ../../../.venv/Scripts/python.exe build.py
"""
import json
import random
import re
from collections import Counter
from datetime import datetime, timedelta

random.seed(20261031)

TARGET = 500
N_NOISE = 17

ASPECTS = {
    "PERF": ("Performance & Reliability", "page/board load speed, lag, outages, errors, data not saving or lost"),
    "INT": ("Integrations & API", "Slack, GitHub, Google Drive, Zapier, Salesforce, Teams and other connectors, webhooks, public API"),
    "BOARD": ("Boards & Tasks", "kanban boards, task cards, custom fields, subtasks, dependencies, templates, drag-and-drop"),
    "BILL": ("Billing & Pricing", "charges, invoices, seats, refunds, plan changes, price levels and cancellation"),
    "NOTIF": ("Notifications", "email, in-app and push notifications, digests, mentions, reminders"),
    "PERM": ("Permissions & Sharing", "roles, guest access, project privacy, sharing links, audit of access"),
    "MOB": ("Mobile App", "iOS and Android apps: crashes, sync, missing features, mobile UX"),
    "SSO": ("SSO & Login", "SAML/SCIM, Okta/Azure AD, Google sign-in, 2FA, password reset, sessions"),
    "SPRINT": ("Sprints & Planning", "sprints, backlog, story points, burndown, velocity, capacity planning"),
    "REPORT": ("Reports & Dashboards", "dashboards, charts, workload, time-tracking and cycle-time reports"),
    "IMPEX": ("Import & Export", "importing from Trello/Asana/Jira/CSV, exporting data and backups"),
    "SUPPORT": ("Customer Support", "responsiveness and quality of the vendor's support team"),
}

# Relative weight of an aspect being picked as the main topic of a ticket.
WEIGHTS = {"PERF": 19, "INT": 13, "BOARD": 13, "BILL": 11, "NOTIF": 8, "PERM": 7, "MOB": 7,
           "SSO": 6, "SPRINT": 5, "REPORT": 2.0, "IMPEX": 1.7, "SUPPORT": 1.8}

# Content bank. Each line: SENTIMENT|subject|body[|EXTRA_ASPECT:SENT,...]
# N = negative, U = neutral, P = positive
BANK = {
"PERF": """
N|Boards extremely slow|Our main board takes {secs} seconds to load since {day}. We have maybe 300 cards on it, nothing crazy. Tried {browser}, cleared cache, same thing.
N|App down?|Is the app down? Getting "{err}" on every page since about {time}. Status page says all systems operational which is... not true.
N|Changes not saving|I edited a task description, hit save, refreshed and it's gone. Happened {count} times today. I'm now copying everything into notepad before saving like it's 2005.
N|Lag when typing in comments|Typing in the comment box lags about a second behind my keystrokes. It's unusable for anything longer than a sentence.
N|Outage during our sprint planning|You were down for almost an hour during our sprint planning on {weekday} morning. 25 people on a call staring at a spinner. Can we get an incident report please?
N|loading forever|just a loading spinner forever on the project overview. nothing else loads.
N|Data reverted after outage|After yesterday's outage about {count} tasks in "{project}" reverted to an older state. Assignees and due dates from last week are back. Please tell me you have backups.
N|Timeline view freezes browser|Opening the timeline view on a project with roughly 800 tasks freezes the whole tab in {browser}. Eventually I get the "page unresponsive" dialog.
N|Search returns nothing|Search takes forever and half the time returns nothing. I searched for a task I created 10 minutes ago, exact title, zero results.
N|Third outage this month|This is the third outage this month. We're on Enterprise and the contract says 99.9% uptime. I need to know what's going on and what you're doing about it.
N|Dashboard load time|Love that I can make a coffee while waiting for the dashboard to load. Really helps me cut down on actual work. Please fix.
N|Everything sluggish after release|Since the last release everything feels sluggish. Opening a task used to be instant, now it's 3-4 seconds every time. Multiply that by a hundred tasks a day per person.
N|Attachments fail at 99%|Attachments over ~{mb}MB fail at 99% with "Upload failed". Smaller files go through fine. We attach design files constantly so this is a big deal for us.
N|Duplicate tasks|When the page is slow and I click Create task twice I end up with two tasks. Sometimes three. Some kind of debounce would be nice.
N|"Something went wrong" every 20 min|Getting "Something went wrong, please reload" every 20 min or so and losing whatever I was in the middle of typing.
N|Real-time updates stopped|Real-time updates stopped working for our team. I move a card, my colleague doesn't see it until they refresh. This used to be live.
N|Blank white page|Whole workspace shows a blank white page. Console is full of JS errors. Tried incognito and a different laptop. Our {city} office sees the same thing.
N|Huge memory usage|The web app tab is using 2.5GB of RAM after a few hours open. My laptop fans sound like a jet engine.
N|Comments vanishing|Posted a comment on a task, it showed up, then vanished a few seconds later. My colleague says he never saw it. Happened twice this week.
N|Gantt export crashing|Gantt export crashes the page every time. we need this for a client report on {weekday}!!
N|Slow for our EU team|Our team in {city} reports load times about 3x worse than our US team. Do you have EU hosting? It's painful for them every morning.
N|Recurring tasks not created|Recurring tasks scheduled for Monday didn't get created this week. Nobody noticed until standup on Wednesday.
N|Task links 404|Shared links to tasks open a "404 Not found" page for about half the team. The same link works for me. We've checked they're members of the project.
N|Downtime, no communication|You had at least 40 minutes of downtime on {date} and there was nothing on your status page. If you can't prevent outages at least tell us about them.
N|everything slow today|everything is slow today. boards, tasks, search, all of it. is something going on?
N|Lost an hour of work|Spent an hour writing a spec in the task description. The editor said "Saved". Came back after lunch and the description is empty. I am beyond frustrated right now.
N|Filters make list view crawl|Applying more than two filters on the list view makes it crawl, 10+ seconds per change. Without filters it's fine.
N|502 when moving cards|Getting intermittent 502s when moving cards between columns. The card snaps back to the original column. Network tab shows the PATCH request failing.
N|Can't open tasks|Clicking any task gives me "{err}". Started about {time}. Can't do anything.
N|Unusable this week|Honestly the app has been close to unusable this week. Pages time out, edits get lost, and I've had to refresh probably 50 times a day. We're evaluating whether to stay.
N|Slow page loads in Safari|Page loads in Safari are noticeably worse than Chrome, like 5-6 seconds for a board. Half our design team uses Safari.
N|Status page always green|Your status page is always green even when the app clearly isn't working. Right now nobody in our org can load boards.
N|site down|site down again??
N|Board won't load|board wont load. at all. {err}
N|Performance is killing us|ok so I've been patient about this for a while but it's getting ridiculous, every morning around 9 when our whole team logs in the boards take forever, sometimes the cards load but the columns don't, sometimes we get kicked to the login page, and then by 10:30 it's fine again, which makes me think you just don't have enough capacity for the morning peak in our region, we're {count} people losing maybe 20 minutes each a day, do the math, please look at this properly and not just tell me to clear my cache
N|Data missing from project|Opened "{project}" this morning and the last two weeks of comments are gone. Activity log shows nothing was deleted. Where did they go? This is client work and I need it back today.
N|Autosave conflicts|If two people edit the same task description, whoever saves last silently overwrites the other person. No warning, no merge, nothing. Lost a long write-up from our PM this way.
N|Errors on file preview|PDF previews fail with "Preview unavailable" for anything over a few pages. Downloading works but previews used to be the whole point.
U|Status page subscription|Can we subscribe to status page updates by email or a webhook? We want incidents posted in our ops channel.
P|Thanks for fixing lag|The typing lag in comments is gone after the patch. Thanks for jumping on it so quickly.
P|App feels snappy again|Just wanted to say the app feels snappy again after the infrastructure work you announced. Our morning slowdowns are gone.
P|No issues during migration|We moved 30 projects over the weekend and didn't hit a single error. Very smooth.
P|Fast incident response|Noticed the outage at 8:50, it was fixed by 9:05 and you'd already posted an update. That's how it should be done.
U|Maintenance windows?|Do you publish planned maintenance windows anywhere? We'd like to avoid scheduling releases during them.
U|Uptime numbers for vendor review|Our security team is asking for your uptime stats for the last 12 months as part of the vendor review. Where can I find these?
U|Supported browsers|Which browsers are officially supported? A few of our people are still on Safari 15.
U|Offline mode?|Is there any kind of offline mode for the web app? Part of our field team has very spotty connections.
U|Autosave interval|How often does the task editor autosave? Just want to know whether I should tell my team to hit save manually.
U|Max cards per board|Is there a recommended max number of cards per board before performance degrades? Ours is at about 1,200 and growing.
U|Data center location|Where are your servers located? A client is asking whether our project data stays in the EU.
P|Speed improvements, thank you|Whatever you did in the last release, boards load noticeably faster. Went from ~6s to under 2s for us. Thank you!
P|Thanks for the postmortem|Thanks for fixing the outage so fast yesterday and for the detailed postmortem. Really appreciated the transparency.
P|Search is way better|The new search is fast and actually finds things now. Huge improvement.
P|Rock solid|Been using you for 2 years with a 60-person team and I can count the outages on one hand. Just wanted to say that.
P|Timeline smooth now|timeline view is buttery smooth now, nice work
""",
"INT": """
N|{int} integration keeps disconnecting|Our {int} integration keeps disconnecting every few days and we have to re-authorize it. Nobody gets told it broke, so we just silently miss updates.
N|GitHub PRs not linking|PRs that reference the task ID (e.g. WEB-{count}) aren't linking anymore. Worked fine until last week. Webhook deliveries on the GitHub side show 200s.
N|Slack posts duplicated|Since the Slack app update every task update posts twice in our channel. The channel is unreadable now.
N|Zapier trigger not firing|The "New task in column" Zapier trigger stopped firing on {date}. Zap history shows no runs at all. Other triggers still work.
N|API rate limit too low|We hit the API rate limit (100 req/min) just syncing one project. That's way too low for a business plan. Our nightly sync now takes 3 hours.
N|Google Drive attach error|Attaching from Google Drive gives "Unable to access file" even for files I own. Disconnecting and reconnecting Drive doesn't help.
N|Webhook payload changed|Your webhook payload changed (assignee is now an array instead of an object) and it broke our internal tooling. Was there a changelog I missed? Please version this stuff.
N|Salesforce sync duplicates|Salesforce sync created {count} duplicate tasks overnight for the same opportunity. Had to clean them up by hand. Second time this month.
N|Teams integration is bare|The Microsoft Teams integration only posts a link, no preview, no actions. Compared to the Slack one it's basically nothing, and half our company is on Teams.
N|Calendar sync off by a day|Due dates synced to Google Calendar show up one day early. I'm in {tz}. Looks like a UTC conversion thing.
N|No GitLab integration|Still no native GitLab integration?? We moved off GitHub in the spring and now we're stuck with Zapier hacks.
N|API docs wrong|Your API docs say the /tasks endpoint supports updated_since but it returns 400 when I pass it. Either the docs are wrong or the API is.
N|Figma embeds broken|Figma embeds in task descriptions show a gray box now. Clicking does nothing.
N|Slack slash command failing|/tasks create in Slack just returns "dispatch_failed". It's been like that for 2 days.
N|Outlook add-in does nothing|The Outlook add-in to turn emails into tasks fails silently. Click create task, spinner, nothing happens.
N|Bitbucket branches|Bitbucket integration doesn't pick up branches anymore, only commits.
N|Slack posted private board|Fantastic, the Slack integration posted updates from our private HR board into #general. Exactly what I wanted on a Friday afternoon. Need this fixed and an explanation.|PERM:N
N|HubSpot field mapping|HubSpot integration only maps 3 fields?? We need custom properties to come through, otherwise it's pointless for us.
N|API pagination broken|The API's next_cursor sometimes returns the same page again, so our sync loops forever. Reproducible on the /comments endpoint.
N|Zapier missing custom fields|Can't access custom fields in Zapier, only title, description and assignee. Which makes most of our zaps impossible.
N|slack integration broken|slack integration broken since this morning
N|Webhooks delayed by hours|Webhooks are arriving 2-3 hours late. We use them to trigger deployments when a card hits "Ready to ship", so right now our release pipeline is basically stuck. Timestamps in the payload show the event time, so the delay is clearly on your side. Is there a queue backlog?
N|GitHub app permissions|Installing the GitHub app asks for full read/write access to every repo in our org. Our security team won't approve that. Can it be scoped to selected repos like every other tool does?
U|Two-way Jira sync?|Is a two-way sync with Jira possible? Our engineering team won't leave Jira but the rest of the company works in your tool.
U|API token scopes|Can API tokens be scoped to a single project? We'd like to give a contractor's script limited access.
U|Webhook retries|What's your webhook retry policy if our endpoint returns a 5xx? How many attempts and over what period?
U|Request: Linear integration|Feature request: an integration with Linear. Some teams on our side use it for bugs and we'd like them linked to our roadmap here.
U|Zapier vs native {int}|Do you recommend Zapier or the native {int} integration? Trying to decide before we roll it out to 200 users.
U|GraphQL / SDK?|Is there a GraphQL API or just REST? And is there an official Python SDK?
U|Slack app scopes|Our Slack admin wants to know exactly which scopes your Slack app requests and why it needs channels:history.
P|GitHub integration is great|The GitHub integration is honestly the reason we picked you. PRs auto-moving cards to In review saves us so much nagging.
P|Love the new Slack app|New Slack app is great, being able to create tasks from a message with the shortcut is a game changer for our support team.
P|Your API is a pleasure|Just wanted to say your API is really well designed. Built our internal reporting sync in an afternoon.
P|zapier custom fields|zapier integration works perfectly now, thanks for adding custom fields to it
P|Calendar sync fixed|Google Calendar sync finally handles timezones right. Thanks for fixing it.
""",
"BOARD": """
N|Move card to another board|There's no way to move a card to a different board and keep its comments and attachments? Copy loses everything. This is such a basic need.
N|Custom field values gone|All values in our "Client" dropdown custom field are blank on about {count} cards. The field still exists, it's just empty.
N|Subtasks don't inherit|When I create subtasks they don't inherit the parent's assignee or due date. Every time I have to set it manually on like 10 subtasks.
N|Drag and drop broken in Firefox|Drag and drop on the kanban board doesn't work in Firefox. The card lifts then drops right back. Works in Chrome.
N|Dependencies not enforced|Task dependencies are purely cosmetic? I can mark a blocked task as done even if its blocker is still open. Kind of defeats the purpose.
N|Need bulk archive|Archiving a done column requires clicking into each card. With 80 cards that's 80 clicks. Please add bulk archive.
N|Card order not saved|Dragging cards within a column randomly puts them in the wrong position after refresh. The order just doesn't stick.
N|WIP limits not enforced|WIP limits only show a warning and you can still drop cards past the limit. We want it enforced, or at least make it configurable.
N|Due date off by one|Setting a due date makes it show as the previous day in list view but correct in board view. Very confusing for the team.
N|Renamed column, lost cards|Renamed a column from "QA" to "Testing" and all {count} cards in it went to "No status". wtf
N|bulk edit too limited|bulk edit only lets me change assignee?? need to bulk change labels and due dates too
N|Label limit|Why is there a limit of 20 labels per board? We're an agency with 35 clients and we label by client.
N|Pasting strips formatting|Pasting from Google Docs into a task description strips all the bullets and headings. Pasting markdown does nothing either.
N|Templates skip checklists|Task templates don't copy checklists. Which is the main reason we use templates in the first place.
N|Swimlanes don't remember state|Swimlanes collapse every time I reload. Can it remember my state please
N|Assignee hidden on cards|Oh good, the new card design hides the assignee avatar unless you hover. Because who needs to know who's working on what.
N|Card covers too big|Card cover images are huge now and I can see about 4 cards per column on my laptop. Please make covers optional.
N|Checklist reorder broken|Can't reorder checklist items by dragging anymore. It worked last month.
N|Task history incomplete|Task activity history doesn't show custom field changes, so when a date moves nobody knows who moved it.
N|Board filters reset|My saved filters on the board reset every time someone else edits the board settings. Have to rebuild them a few times a week.
N|cards duplicating|cards duplicating when I drag them??
N|Automations firing twice|Our "move to Done -> set completed date" automation fires twice and sometimes overwrites the date with the next day. We rely on that date for client invoicing so we now have to double check every card manually at the end of the month, which kind of defeats the point of automating it.
N|Can't filter by empty field|There's no way to filter for cards where a custom field is empty. I want to find all tasks without an estimate before planning and I literally can't.
N|Can't collapse columns|There's no way to collapse empty columns on the board, so we scroll sideways all day on smaller screens.
N|Mentions in descriptions|@mentioning someone in a task description doesn't link to them like it does in comments. Inconsistent and confusing.
U|Required custom field?|Is there a way to make a custom field required before a card can move to "Done"?
U|Board as template|Can I save an existing board as a template including columns and automations, but without the cards?
U|Request: card aging|Feature request: show how long a card has been in its current column (card aging). Trello had this and our team misses it.
U|Formula fields?|Do custom number fields support formulas? e.g. hours remaining = estimate - logged.
U|Subtask depth|How many levels deep can subtasks go? Trying to model epics > stories > tasks.
U|Restore a deleted card|A teammate deleted a card by accident about an hour ago. Can it be restored? It had a lot of comments on it.
U|Keyboard shortcuts|Is there a list of keyboard shortcuts somewhere? Especially for moving cards between columns.
U|Color cards by field|Would be nice to color cards by a custom field value, e.g. priority. Is that on the roadmap?
P|New automations are great|The new board automations are great. "When moved to Done, notify the client channel and archive after 7 days" just works.
P|Marketing team loves boards|Our marketing team switched from spreadsheets to your boards last month and everyone loves it. So much clearer who's doing what.
P|Custom fields + filters|Custom fields plus filters is an excellent combo, we finally retired our tracking spreadsheet.
P|bulk edit!!|thanks for adding bulk edit!! been waiting ages for this
P|Task panel redesign|The redesigned task detail panel is so much cleaner. Nice job.
P|Templates save us hours|Task templates have saved us hours onboarding new clients. Great feature.
""",
"BILL": """
N|Charged twice|We were charged twice this month, two charges of {amount} on {date}. Please refund the duplicate ASAP.
N|Billed for removed users|I removed {count} users last month but we're still being billed for them. The seat count on the invoice shows the old number.
N|Renewal price jump|Our renewal went up 38% with zero heads up. Got the invoice and that's how I found out. Not ok.
N|Invoices missing|The invoices page says "No invoices" but we've been paying since March. Accounting needs PDFs, including {inv}.
N|Cannot cancel|I've tried to cancel 3 times. The cancel button just takes me back to the plans page. Please cancel our account and stop charging my card.
N|VAT number not on invoice|Our invoices don't show our VAT number so our finance team in {city} can't reclaim it. I added it in settings weeks ago.
N|Guests billed as seats|Why are guest users counted as paid seats? Your pricing page says guests are free.
N|Downgrade mid-year|Want to downgrade from Business to Starter mid-year and was told I have to wait until renewal. So we keep paying for features we don't use.
N|Card declined incorrectly|Payment keeps failing with "card declined" but the card works everywhere else and our bank sees no attempt. Account now says it'll be locked in 3 days.
N|Proration makes no sense|Added 2 users and got charged {amount}?? That's way more than 2 seats. Nobody can explain the proration math to me.
N|Cancel process|Love how upgrading takes one click but cancelling needs an email, a call, and apparently a blood sample.
N|Trial auto-charged|The free trial converted to paid without any reminder email. We didn't intend to continue. Please refund {amount}.
N|5 seat minimum|Minimum 5 seats on Business is a lot for a team of 3. We'd happily pay for 3, not 5.
N|Wrong currency|We're being billed in USD although our account is set to EUR. Bank fees on every single invoice.
N|Sales tax on exempt account|We're a tax-exempt nonprofit and have sent the certificate twice. Still seeing sales tax on our invoices.
N|SSO tier misleading|Pricing page lists SSO under Business but it's actually Enterprise only. We upgraded specifically for that.|SSO:N
N|Refund not received|Refund was promised on {date}, still nothing on our card statement. Ref {inv}.
N|too expensive now|honestly with the new pricing it's just too expensive for what it is. looking at alternatives
N|Charged after cancelling|We cancelled on {date} (have the confirmation email) and got charged {amount} again this month.
N|Invoice wrong|invoice is wrong. again.
N|Billing nightmare|I've now spent three weeks trying to get a correct invoice. First it had the wrong company name, then the wrong seat count, then it was in the wrong currency, and every time I write in I get a new invoice with a new mistake. Our finance team is refusing to pay until it's right and now your system is threatening to suspend us for non-payment. Please have one person own this.
N|Seat count jumped|Our seat count jumped from 45 to 61 overnight and we didn't add anyone. Looks like people who only got invited to one task were counted.
P|Easy plan change|Upgraded to Business mid-month and the proration was clear and fair. Appreciate not having to email anyone.
P|Credit for the outage|Thanks for proactively applying a credit to our account after last week's outage. Didn't even have to ask.|PERF:N
U|Switch to annual|How do we switch from monthly to annual billing, and does the discount apply right away?
U|Pay by bank transfer|Can we pay by bank transfer against a PO instead of credit card? Procurement requires it for anything over {amount}.
U|Nonprofit discount?|Do you offer a nonprofit or education discount? We're a small charity with about 12 staff.
U|Change billing contact|Please change our billing contact email to finance@{domain}. The current one belongs to someone who left.
U|Active user definition|How do you define an active user for billing? Is someone who only comments counted?
U|W-9 request|Our AP team needs your W-9 to set you up as a vendor. Can you send it over?
U|Mid-cycle upgrade credit|If we upgrade to Enterprise mid-cycle, is the remaining Business balance credited?
P|Refund sorted quickly|Refund for the double charge showed up in 2 days, and Sarah from your team kept me posted the whole time. Thanks!|SUPPORT:P
P|Fair pricing|For what we get, the pricing is very fair compared to the big names. Renewed for another year.
P|Startup discount|Thank you for the startup discount, it really made a difference for us this year.
""",
"NOTIF": """
N|Too many emails|I get an email for every single comment on every task I'm watching. 200+ emails a day. The digest setting doesn't seem to do anything.
N|No email notifications|Haven't received any email notifications since {date}. Checked spam. Settings are all on.
N|Mentions don't notify|@mentions don't notify people outside my team. They only see it if they happen to open the task.
N|Push notifications late|Push notifications arrive 30-40 minutes late. By the time I see "you were assigned" the meeting is over.
N|Notified of my own actions|Why do I get notified about changes I made myself? Every time I move a card I get a notification about it.
N|Can't mute a project|There's no way to mute a single noisy project. It's all or nothing.
N|Reminders at 3am|Due date reminders fire at 3am my time. My profile timezone is correct ({tz}).
N|Badge stuck|The red badge on the bell icon says 9+ but the inbox is empty. Mark all as read does nothing.
N|47 emails overnight|Thanks for emailing me 47 times overnight about a bulk edit someone did. Really enjoyed that inbox this morning.
N|Empty digest|Daily digest emails arrive but they're empty, just the header and footer.
N|Notification opens wrong task|Clicking a notification opens a completely different task than the one it mentions.
N|Emails going to spam|All your notification emails land in spam for our whole Outlook tenant. Are your SPF/DKIM records set up correctly?
N|Unsubscribe link 404|The unsubscribe link at the bottom of notification emails goes to a 404.
N|Preferences reset|My notification preferences reset to default after every update. Third time now.
N|notifications not working|not getting any notifications on desktop anymore
P|Per-project notification settings|Per-project notification settings are a lifesaver. Muted the noisy ops board and kept everything else.
U|Notify on status change only|Is it possible to get notified only when a task moves into a specific column, like "Ready for review"?
U|Weekly digest|Can the digest be weekly instead of daily? Daily is too much for our execs.
U|Default settings for new members|Can admins set default notification settings for new members? New people are drowning in emails their first week.
U|Slack DMs instead of email|Can notifications go to Slack DMs instead of email?
U|Quiet hours|Feature request: quiet hours for push notifications, at least on weekends.
P|Notification inbox|The new notification inbox with filters is excellent. I finally feel on top of things.
P|Smart digest|The smart digest is really well done. One email in the morning with what actually matters.
P|less noise|notifications are much less noisy since the update, thank you
""",
"PERM": """
N|Guest sees all projects|Our guest user (a client) could see every project in the workspace, not just the one we invited them to. This is a serious problem for us.
N|Anyone can delete tasks|Any member can delete any task. We need to restrict deleting to admins. We've lost work to accidental deletes twice.
N|Can't transfer ownership|The original workspace owner left the company and we can't transfer ownership. Admins can't change anything about her account.
N|Private tasks in search|Tasks from a private project show up in search results for people who aren't members. The titles are visible.
N|Roles too coarse|Roles are only Admin/Member/Guest. We need something like "can edit but not delete" or "view only for this project". Way too coarse for a company our size.
N|Invite links never expire|Invite links never expire and anyone with the link can join. Our security team flagged this.
N|View-only not enforced|I shared a board as "view only" with a contractor and they were able to edit cards.
N|Removed user still notified|Removed an ex-employee {count} days ago and they're still getting notification emails with task contents. How??
N|Interns can delete roadmap|Great that interns can delete the entire roadmap project with one click. Super secure.
N|Can't share one task|There's no way to share a single task with an external person without giving them access to the whole project.
N|Team access not applied|Added a team to a project with edit rights but members of that team get "You don't have access".
N|No permission audit log|There's no log of who changed permissions. Someone made a project public and we have no idea who.
N|Guest invited by member|Regular members can invite guests without admin approval. One of our PMs invited a freelancer into the finance project last week and we only found out by accident.
N|Admins can't see private projects|As a workspace admin I can't see or manage private projects. When someone leaves we have no way to recover their private boards.
N|Shared link shows comments|The public share link for a board also exposes internal comments. Our client saw some, let's say, candid remarks about their feedback. Please let us hide comments on shared views.
N|Permission change took effect late|Removed a contractor from a project and they could still open it for about 6 hours afterwards. Is there caching on permissions?
U|Custom roles on Business?|Do you support custom roles on the Business plan, or is that Enterprise only?
U|Guest limits|How many guests can we invite per paid seat?
U|Restrict signups to our domain|Can we restrict sign-ups to only our company email domain?
U|Project-level admin|Is it possible to make someone admin of one project without making them a workspace admin?
U|Disable public links|Can public share links be disabled workspace-wide? Compliance asked.
P|Granular guest permissions|The new granular guest permissions are exactly what we needed for client work. Thank you.
P|Audit log saved us|The audit log on Enterprise already saved us once. Great addition.
""",
"MOB": """
N|iOS app crashes on launch|iOS app crashes immediately on launch since updating to {ver}. iPhone 14, iOS 18.1. Reinstalled twice.
N|Android app not syncing|Android app shows tasks from 3 days ago. Pull to refresh does nothing. Pixel 8, app version {ver}.
N|Can't attach photos on mobile|Can't attach photos from the mobile app, it just spins. Our site managers need to upload photos from the field.
N|Mobile app missing features|Mobile app can't edit custom fields or see dependencies. It's basically read-only for how we use it.
N|Dark mode unreadable|Dark mode on Android makes label text black on dark gray. Can't read anything.
N|Mobile keeps logging me out|The mobile app logs me out every day. Then I have to do the whole SSO dance on my phone again.|SSO:N
N|No real iPad layout|There's no iPad layout, it's just the phone app blown up. Lots of wasted space.
N|Battery drain|The Android app is my top battery user even when I'm not using it. 18% yesterday.
N|Mobile is slow|Really appreciate the mobile app's new feature where every tap takes 3 seconds. Very zen.
N|Keyboard covers comment box|On iPhone the keyboard covers the comment box so I can't see what I'm typing.
N|Offline edits lost|Made a bunch of updates in the mobile app on a flight. When I landed none of them synced.
N|Push opens wrong screen|Tapping a push notification on Android opens the home screen instead of the task.|NOTIF:N
N|mobile app|mobile app is honestly the worst part of the product. slow, crashes, missing stuff.
N|Android app won't open links|Task links sent in Slack open in the mobile browser instead of the Android app, and the mobile browser version asks me to log in every time.
N|Can't create subtasks on mobile|You can view subtasks in the iOS app but not create them. Every time I'm away from my desk I have to remember to add them later.
U|Mobile offline?|Does the mobile app work offline at all?
U|Intune deployment|Can the iOS app be deployed through our MDM (Intune)? We need app config for managed devices.
U|Widget request|Feature request: a home screen widget showing my tasks due today.
U|Minimum Android version|What's the minimum Android version supported? Some of our warehouse devices are on Android 10.
P|New mobile app|The new mobile app is so much better. Fast, and I can actually manage my board from my phone now.
P|iOS widget|Love the iOS widget! Exactly what I wanted.
P|Voice quick add|Quick add with voice in the mobile app is great for capturing tasks on the go.
""",
"SSO": """
N|SAML login failing|SAML login with Okta fails with "Invalid assertion" since this morning. Nobody on our team can log in. URGENT.
N|SCIM not deprovisioning|Users deactivated in Azure AD are not being deprovisioned via SCIM. Still active here and still taking seats.
N|2FA SMS not arriving|2FA SMS codes don't arrive. Tried 5 times. I'm locked out of my account.
N|Password reset email missing|Requested a password reset 4 times, no email. Not in spam either.
N|Logged out constantly|I get logged out every couple of hours on desktop. Remember me is checked.
N|SSO Enterprise only|SSO being Enterprise-only is frustrating. We're 40 people, need SSO for compliance, and the jump in price is huge.|BILL:N
N|Google login loop|Sign in with Google sends me in a loop back to the login page. Cleared cookies, tried incognito.
N|Switching accounts logs me out|I have two workspaces with different emails and switching between them logs me out of both.
N|Contractors locked out|After we enforced SSO our external contractors (not in our IdP) can't log in at all. There's no way to exempt them.
N|IdP-initiated login|The Okta app tile takes users to your marketing site instead of logging them in. IdP-initiated login doesn't seem to be supported.
N|Recovery codes don't work|Lost my phone with the authenticator app on it. The recovery codes I saved don't work.
N|cant log in|cant log in. sso error
N|Okta group sync|Okta group push isn't mapping to teams anymore. New hires get created as users but land in no team, so they can't see any projects on day one. We onboard about 15 people a month so this is a lot of manual fixing.
U|Azure AD SAML setup|We're setting up SAML with Azure AD. Can you share the entity ID and ACS URL? The docs mention them but I can't find them in admin settings.
U|Enforce 2FA|Can admins enforce 2FA for all members?
U|Session length|Can we configure session length? Security wants 8 hours max.
U|OneLogin support|Do you support OneLogin or only Okta and Azure?
P|Okta setup easy|Set up Okta SSO and SCIM in about 20 minutes. Docs were clear. Nice.
P|Passkeys|Passkey login is great, never going back to passwords.
""",
"SPRINT": """
N|Burndown flat|Burndown chart shows a flat line even though we closed 30 points this sprint. Seems to only count tasks closed on the last day.
N|Unfinished tasks don't roll over|When we close a sprint, unfinished tasks don't roll over to the next sprint. They go back to the backlog and lose their sprint history.
N|Story points missing from backlog|The story points column disappeared from the backlog view after the update. It's still on the cards though.
N|No cross-team planning|We have 3 squads and there's no way to see capacity across all of them. Each sprint is siloed.
N|Velocity ignores scope change|The velocity report doesn't account for scope added mid-sprint, which makes it pretty useless.
N|Sprint start date wrong|Started a sprint on {weekday} and it shows the start date as the previous week. Throws off all the reports.
N|Backlog reorder slow|Our backlog with 600 items is painfully slow to reorder. Each drag takes several seconds.|PERF:N
N|Hours estimates|You only support story points. Our client contracts are in hours so we keep a separate spreadsheet for estimates.
N|Sprint goal wiped|The sprint goal field gets wiped whenever you edit the sprint dates.
N|Tasks vanish on sprint close|Nothing like closing a sprint and watching 14 tasks vanish into the void. Thrilling.
U|Variable sprint length|Can sprints be different lengths? We do 2-week sprints but a 1-week hardening sprint before releases.
U|Individual capacity|Is there a way to set individual capacity per sprint, e.g. someone on vacation for 3 days?
U|Epics?|Do you have epics or is the recommended way to use parent tasks?
U|Request: retro board|Feature request: a built-in retrospective board linked to each sprint.
U|Subtasks across sprints|What happens to subtasks when the parent is moved to the next sprint?
P|Sprint planning view|The new sprint planning view is great. We cut our planning meeting from 2 hours to 45 minutes.
P|Capacity bars|capacity bars on the sprint board are super useful. thanks!
P|Burndown accurate|Burndown is accurate now after the fix. Our scrum master is very happy.
""",
"REPORT": """
N|Dashboard numbers mismatch|Dashboard says 42 open tasks, list view with the exact same filter says 57. Which one is right?
N|No scheduled reports|There's no way to schedule a report to be emailed weekly. Our directors want it in their inbox, not another login.
N|Time report shows 0h|The time tracking report shows 0h for everyone in September even though we logged hours.
N|Charts too basic|Charts are very basic. Can't group by custom field, can't filter by a proper date range.
N|Dashboard PDF cut off|PDF export of the dashboard cuts off the right half of the charts.
N|Workload counts done tasks|Workload view counts completed tasks as current workload, so everyone looks overloaded.
U|Cross-project dashboard|Can I build a dashboard across multiple projects or is it per-project only?
U|Cycle time report?|Is there a report for average time in each status (cycle time)?
U|Embed dashboards|Can a dashboard be embedded in Confluence or Notion?
P|Portfolio dashboard|The portfolio dashboard is fantastic, I use it every Monday with leadership.
P|Cycle time report|Thanks for the cycle time report, exactly what our eng managers wanted.
""",
"IMPEX": """
N|Trello import incomplete|Imported from Trello and all attachments and comments are missing. Only the card titles came through.
N|CSV export missing fields|CSV export doesn't include custom fields or subtasks. We need a full export for our auditors.
N|Asana import stuck|Asana import has been stuck at 63% for two days.
N|Excel export encoding|Exporting to Excel turns all the German umlauts into garbage characters.
N|No full backup export|There's no way to export the whole workspace as a backup. That's a hard requirement for us.
N|CSV import mapping|CSV import put due dates into the description field and ignored the assignee column.
U|Monday.com importer?|Is there an importer from Monday.com or should we go through CSV?
U|Export format|What format is the full workspace export? JSON?
U|Data after cancellation|If we cancel, how long do you keep our data, and can we get a full export first?
P|Jira import smooth|Jira import worked flawlessly, about 4,000 issues with comments. Impressed.
P|CSV importer|CSV importer with field mapping is really nice
""",
"SUPPORT": """
N|No reply in a week|I opened a ticket a week ago and nobody has replied. This is my third follow-up.
N|Chatbot useless|Your chatbot keeps sending me help articles that have nothing to do with my question. I want to talk to a human.
N|Closed without a fix|My last ticket was closed as "resolved" but nothing was fixed. Nobody even asked me if it worked.
N|US hours only|Support is only available in US hours. We're in {city} and every reply takes a full day round-trip.
N|Canned responses|Every reply I get is copy-paste "have you tried clearing your cache". Yes. Three times.
N|Need escalation|I need someone to escalate this. We're an Enterprise customer and apparently get the same response time as free users.
U|Phone support?|Do you offer phone support on the Business plan?
U|Dedicated CSM?|Do Enterprise accounts get a dedicated customer success manager?
P|Shoutout to Ana|Shoutout to Ana from support who stayed on chat with me for an hour to sort out our migration. Amazing.
P|Fast weekend reply|Wow, a reply within 10 minutes on a Sunday. Thank you!
P|Best support|Your support team is the best I've dealt with at any SaaS company. Always fast and actually technical.
P|That fixed it|Thanks Marco, that fixed it. Appreciate the quick turnaround.
""",
}

FIRST = ["Priya", "Tom", "Mark", "Elena", "Jonas", "Aisha", "Carlos", "Mei", "Daniel", "Sophie", "Raj", "Hannah",
         "Lukas", "Fatima", "Ben", "Chloe", "Diego", "Ingrid", "Kenji", "Olivia", "Sam", "Tariq", "Nora", "Pete"]
LAST = ["Shah", "Keller", "O'Brien", "Novak", "Lindqvist", "Mensah", "Ruiz", "Chen", "Kowalski", "Patel", "Brennan", "Haas"]
COMPANIES = ["Brightline Studio", "Nordwave Logistics", "Pixelforge", "Harbor & Finch", "Quantive Labs", "Greenleaf Health",
             "Atlas Robotics", "Bluepeak Media", "Copperline", "Fernhill Agency", "Tidewater Analytics", "Orbit Retail"]
ROLES = ["Project Manager", "Ops Lead", "IT Admin", "Head of Engineering", "Office Manager", "Scrum Master",
         "Product Owner", "Marketing Director", "COO", "Delivery Lead"]


def _date():
    d = datetime(2026, 7, 1) + timedelta(days=random.randint(0, 110))
    return random.choice([d.strftime("%b %d").replace(" 0", " "), d.strftime("%d/%m"), d.strftime("%B %d").replace(" 0", " ")])


SLOTS = {
    "secs": lambda: str(random.choice([8, 9, 11, 12, 14, 15, 18, 20, 25, 30, 40, 45])),
    "count": lambda: str(random.choice([3, 4, 6, 7, 9, 12, 15, 18, 23, 31, 40, 57])),
    "err": lambda: random.choice(["Error 502 Bad Gateway", "ERR_SYNC_409", "Something went wrong (code 5003)",
                                  "503 Service Unavailable", "Request failed with status code 500",
                                  "Oops! We couldn't load this page"]),
    "browser": lambda: random.choice(["Chrome 129", "Chrome", "Firefox 131", "Safari 18", "Edge", "Brave", "Arc"]),
    "day": lambda: random.choice(["Monday", "Tuesday", "yesterday", "last Thursday", "the weekend", "Friday's release",
                                  "this morning", "the last update"]),
    "weekday": lambda: random.choice(["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]),
    "time": lambda: random.choice(["9:15am EST", "around 2pm CET", "10:40 PT", "08:05 UTC", "about 11am our time",
                                   "4:30pm", "lunchtime"]),
    "date": _date,
    "int": lambda: random.choice(["Slack", "GitHub", "Google Drive", "Zapier", "Salesforce", "Microsoft Teams", "Figma",
                                  "Bitbucket", "Google Calendar", "HubSpot", "Outlook"]),
    "project": lambda: random.choice(["Q4 Launch", "Website Redesign", "Mobile v3", "Onboarding Revamp", "Client - Acme",
                                      "Brand Refresh", "Data Migration", "Hiring 2026"]),
    "city": lambda: random.choice(["Berlin", "London", "Bangalore", "Sydney", "Toronto", "Amsterdam", "Sao Paulo",
                                   "Singapore", "Austin", "Dublin", "Warsaw", "Manila", "Cape Town"]),
    "tz": lambda: random.choice(["Europe/Berlin", "Sydney time", "IST", "PST", "CET", "Asia/Singapore", "UTC+10"]),
    "ver": lambda: random.choice(["4.12.1", "4.13.0", "4.13.2", "5.0.1", "5.0.3"]),
    "amount": lambda: random.choice(["$1,240.00", "$486.00", "$2,970.00", "$79.00", "$312.50", "$9,600.00", "$145.00",
                                     "EUR 1,104.00", "$5,000"]),
    "inv": lambda: f"INV-2026-{random.randint(10000, 99999)}",
    "hex": lambda: "".join(random.choice("0123456789abcdef") for _ in range(10)),
    "acct": lambda: f"ACC-{random.randint(100000, 999999)}",
    "last4": lambda: str(random.randint(1000, 9999)),
    "mb": lambda: random.choice(["20", "25", "50", "100"]),
    "domain": lambda: random.choice(["brightline.io", "nordwave.com", "pixelforge.co", "quantive.dev", "copperline.net"]),
}


class Fill(dict):
    def __missing__(self, key):
        return SLOTS[key]()


def fill(s):
    return s.format_map(Fill())


PROPER = {"I", "I'm", "I've", "I'd", "I'll", "Slack", "GitHub", "GitLab", "Google", "Zapier", "Salesforce", "Microsoft",
          "Figma", "Bitbucket", "Outlook", "HubSpot", "Okta", "Azure", "SAML", "SCIM", "SSO", "Jira", "Trello", "Asana",
          "Monday", "Monday.com", "Sarah", "Ana", "Marco"}


def safe_lower(s):
    w = re.split(r"[\s,.!?:]", s, maxsplit=1)[0]
    if not w or w in PROPER or (len(w) > 1 and any(c.isupper() for c in w[1:])) or w[0] in "@/\"(":
        return s
    return s[0].lower() + s[1:]


MISSPELL = {"receive": "recieve", "definitely": "definately", "separate": "seperate", "really": "realy",
            "because": "becuase", "which": "wich", "until": "untill", "access": "acess", "notifications": "notifcations",
            "calendar": "calender", "immediately": "immediatly", "tomorrow": "tommorow", "their": "there",
            "it's": "its", "doesn't": "doesnt", "can't": "cant", "don't": "dont", "the": "teh", "please": "pls",
            "anything": "anythign", "together": "togehter", "workspace": "worksapce", "already": "allready"}


def add_typo(s):
    words = list(re.finditer(r"[A-Za-z']+", s))
    cands = [m for m in words if m.group(0).lower() in MISSPELL]
    if cands and random.random() < 0.7:
        m = random.choice(cands)
        rep = MISSPELL[m.group(0).lower()]
        if m.group(0)[0].isupper():
            rep = rep[0].upper() + rep[1:]
        return s[:m.start()] + rep + s[m.end():]
    longw = [m for m in words if len(m.group(0)) >= 6 and m.group(0).islower()]
    if not longw:
        return s
    m = random.choice(longw)
    w = m.group(0)
    i = random.randint(1, len(w) - 3)
    w2 = w[:i] + w[i + 1] + w[i] + w[i + 2:]
    return s[:m.start()] + w2 + s[m.end():]


# ---------------------------------------------------------------- parse bank
CORES = {}  # (aspect, sent) -> list of dict
for code, block in BANK.items():
    for line in block.strip().splitlines():
        parts = line.split("|")
        sent, subj, body = parts[0], parts[1], parts[2]
        extra = []
        if len(parts) > 3:
            for t in parts[3].split(","):
                a, s2 = t.split(":")
                extra.append((a, s2))
        CORES.setdefault((code, sent), []).append({"subject": subj, "body": body, "aspect": code, "sent": sent, "extra": extra})

_cycles = {}


def draw(code, sent):
    key = (code, sent)
    if not _cycles.get(key):
        lst = CORES[key][:]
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

IMPACT = [
    "This is blocking our release.", "We have a client demo tomorrow so any help is appreciated.",
    "Whole team of {count} people is affected.", "This has been going on for over a week now.",
    "Please escalate.", "Can someone look at this today?", "Happy to jump on a call if that helps.",
    "Workspace is {domain} if you need it.", "Not the first time I've reported this.",
    "We're on a deadline this week.", "It's really hurting adoption on our team.",
]
NEUTRAL_TAIL = ["Thanks!", "Appreciate any pointers.", "Couldn't find this in the help center.",
                "Thanks in advance.", "A link to the docs is fine if there is one."]
POS_TAIL = ["Keep it up!", "Cheers", "Great work all round.", "You've made my week."]

TECH_DETAIL = [
    "Tried on wifi and on my phone hotspot, same thing.", "Started right after {day}.",
    "Teammates on both Mac and Windows see it.", "Request ID from the error was req_{hex} if that helps.",
    "Our IT admin confirmed it's not our VPN or firewall.", "Cleared cache, logged out and back in, no change.",
    "It happens maybe 1 in 3 times, not always.", "We didn't change anything on our side.",
    "Same in the desktop app and the browser.", "I can reproduce it on a brand new test project too.",
    "Two other people on my team confirmed it.", "Using {browser} on a 2023 MacBook Pro.",
    "Recorded a Loom, can send it over.",
    "Screenshot attached.", "Let me know if you need logs or a HAR file.",
]
BUGGY = re.compile(r"error|crash|fail|broken|not working|doesn't|won't|wont|stopped|404|502|slow|load|lag|vanish|gone|"
                   r"disappear|loop|sync|duplicat|freez|blank|spinner|down|late|reset|wrong|missing|stuck|can't|cant", re.I)
BILL_DETAIL = [
    "Account ID is {acct}.", "Card ending in {last4}.", "Our finance contact is cc'd.",
    "We're on the annual Business plan.", "Need this sorted before month-end close.",
    "Happy to provide bank statements if needed.",
]
POS_OPEN = ["Not a support request, just feedback:", "Quick note of thanks.", "No issue to report today for once!",
            "Wanted to pass this along to the product team.", "Positive ticket for a change :)"]
CONTEXT = [
    "Quick context: we're a team of {count} using you for client projects.", "Not sure if this is a bug or just me.",
    "Long-time customer here, since 2022.", "We're about two months into the rollout.",
    "Posting this on behalf of our design team.", "Following up on a conversation with your sales rep.",
    "I'm the admin for our workspace.", "Second ticket from me this week, sorry.",
    "We just moved over from Trello a few weeks ago.", "Writing from our {city} office.", "We're evaluating you against a couple of other tools right now.",
]

CONN_SAME = ["\n\nAlso, ", "\n\nSeparate issue: ", " Also ", "\n\nOne more thing - ", "\n\nP.S. ", " On top of that, ",
             "\n\nWhile I have you: "]
CONN_TO_NEG = ["\n\nThat said, ", " But ", "\n\nOne complaint though: ", " However, ", "\n\nUnrelated, but ",
               "\n\nThe one thing that's driving us nuts: "]
CONN_TO_POS = ["\n\nOn the plus side, ", "\n\nTo be fair, ", "\n\nOn a positive note: ", "\n\nThat said, ",
               "\n\nOtherwise we're happy, and "]

GREET = ["Hi team,\n\n", "Hello,\n\n", "Hi there,\n\n", "Hey,\n\n", "Hi Support,\n\n", "Good morning,\n\n",
         "Hello support team,\n\n", "Hi all - ", "Hey folks, ", "Hi,\n\n", "Dear support,\n\n"]


def signoff():
    n = random.choice(FIRST)
    opts = [f"\n\nThanks,\n{n}", f"\n\nRegards,\n{n} {random.choice(LAST)}", "\n\nThanks", f"\n\nCheers,\n{n}",
            f"\n\nBest,\n{n}\n{random.choice(ROLES)}, {random.choice(COMPANIES)}", "\n\nSent from my iPhone",
            "\n\nThanks in advance!", f"\n\n- {n}", f"\n\nKind regards,\n{n} {random.choice(LAST)}\n{random.choice(COMPANIES)}"]
    return random.choice(opts)


def plan_item():
    r = random.random()
    if r < 0.17:  # explicit two-topic ticket
        if random.random() < 0.6:
            sents = ["N", "P"]
            random.shuffle(sents)
        else:
            sents = random.choice([["N", "N"], ["N", "N"], ["N", "U"], ["U", "N"], ["U", "U"], ["P", "P"]])
    else:
        sents = [random.choices(["N", "U", "P"], weights=[75, 15, 10])[0]]
    cores = []
    used = set()
    for s in sents:
        a = pick_aspect(s, exclude=used)
        c = draw(a, s)
        used.add(a)
        used.update(x for x, _ in c["extra"])
        cores.append(c)
    return cores


def compose(cores, channel):
    labels = {}
    for c in cores:
        for a, s in [(c["aspect"], c["sent"])] + c["extra"]:
            labels.setdefault(a, s)
    sents = set(labels.values())
    if "N" in sents and "P" in sents:
        overall = "mixed"
    elif "N" in sents:
        overall = "negative"
    elif "P" in sents:
        overall = "positive"
    else:
        overall = "neutral"

    parts = [fill(cores[0]["body"])]
    if len(cores) > 1:
        if overall == "mixed":
            conn = random.choice(CONN_TO_NEG if cores[1]["sent"] == "N" else CONN_TO_POS)
        else:
            conn = random.choice(CONN_SAME)
        b = fill(cores[1]["body"])
        parts.append(conn + (safe_lower(b) if conn.endswith((", ", " but ", " and ")) else b))
    body = "".join(parts)
    first = cores[0]
    if first["sent"] == "N" and random.random() < 0.4:
        if first["aspect"] == "BILL":
            bank = BILL_DETAIL
        elif first["aspect"] != "SUPPORT" and BUGGY.search(first["body"]):
            bank = TECH_DETAIL
        else:
            bank = []
        if bank:
            if body[-1].isalnum() and random.random() < 0.6:
                body += "."
            k = 2 if random.random() < 0.2 else 1
            body += " " + " ".join(fill(x) for x in random.sample(bank, k))
    reused = first.get("used", 0) > 1
    if first["sent"] == "P":
        if random.random() < (0.6 if reused else 0.15):
            body = random.choice(POS_OPEN) + " " + body
    elif channel != "chat" and random.random() < (0.7 if reused else 0.25):
        body = fill(random.choice(CONTEXT)) + " " + body
    if overall == "negative" and random.random() < 0.3:
        body += " " + fill(random.choice(IMPACT))
    elif overall == "neutral" and random.random() < 0.3:
        body += " " + random.choice(NEUTRAL_TAIL)
    elif overall == "positive" and random.random() < 0.2:
        body += " " + random.choice(POS_TAIL)
    if random.random() < 0.15:
        body = add_typo(body)

    if channel == "chat":
        if random.random() < 0.3:
            body = body.lower()
        if random.random() < 0.15:
            body = "hi, " + safe_lower(body)
    elif channel == "email":
        if random.random() < 0.7:
            body = random.choice(GREET) + body
        if random.random() < 0.65:
            body += signoff()
    elif channel == "web_form":
        if random.random() < 0.25:
            body = random.choice(GREET) + body
        if random.random() < 0.25:
            body += signoff()

    subj = cores[0]["subject"]
    subj = fill(subj)
    if len(cores) > 1 and random.random() < 0.25:
        subj = f"{subj} + {fill(cores[1]['subject']).lower()}"
    if random.random() < 0.15:
        subj = subj.lower()
    return body, subj, labels, overall


NOISE = [
    ("Automatic reply: Re: [{tid}] {subj}", "Thank you for your email. I am out of the office until {date} with limited access to email. For urgent matters please contact {first2} at ops@{domain}.\n\nBest regards,\n{first}"),
    ("Automatic reply: [{tid}] {subj}", "I'm currently on parental leave and will not be checking email. Your message will not be forwarded."),
    ("Out of Office", "Out of office until Monday. Will reply when I'm back."),
    ("test", "test"),
    ("Test ticket please ignore", "Testing the support form from our new SSO setup, please ignore and close."),
    ("Boost your website ranking", "Hello, we noticed your website is not ranking on page 1 of Google. Our SEO experts can guarantee top results in 30 days. Reply YES for a free audit."),
    ("Partnership opportunity", "Hi, I'm reaching out from a lead-gen agency. We help SaaS companies book 20+ demos a month. Open to a quick call this week?"),
    ("Undeliverable: Re: [{tid}] {subj}", "Delivery has failed to these recipients or groups:\n\n{first}@{domain}\nThe email address you entered couldn't be found."),
    ("Re: [{tid}] {subj}", "Sent from my iPhone"),
    ("(no subject)", "Sent from Outlook for Android"),
    ("Re: [{tid}] {subj}", "Thanks, will try that and get back to you."),
    ("Invoice #88213 attached - action required", "Please find attached your invoice. Click here to view the secure document: hxxp://docs-share-secure.top/inv"),
]


def build():
    channels = ["email", "web_form", "chat", "in_app"]
    feedback = []
    while len(feedback) < TARGET:
        ch = random.choices(channels, weights=[45, 25, 20, 10])[0]
        cores = plan_item()
        body, subj, labels, overall = compose(cores, ch)
        nw = len(body.split())
        if nw < 3 or nw > 120:
            continue
        feedback.append((ch, body, subj, labels, overall))

    # interleave noise tickets
    rows = [("fb", f) for f in feedback]
    for _ in range(N_NOISE):
        rows.insert(random.randint(0, len(rows)), ("noise", None))

    start = datetime(2026, 7, 1, 6, 0, 0)
    times = sorted(start + timedelta(seconds=random.randint(0, 120 * 86400)) for _ in rows)
    tid = 48213
    out, items = [], []
    noise_pool = NOISE[:]
    random.shuffle(noise_pool)
    prev_subjects = []
    for i, ((kind, f), t) in enumerate(zip(rows, times), 1):
        tid += random.randint(1, 4)
        ticket_id = f"SUP-{tid}"
        if kind == "fb":
            ch, body, subj, labels, overall = f
            sents = set(labels.values())
            if "N" in sents:
                prio = random.choices(["urgent", "high", "normal", "low"], weights=[7, 30, 50, 13])[0]
                if re.search(r"URGENT|can log in|locked out|is the app down|site down|blocking|blank white page", body, re.I):
                    prio = "urgent"
            elif "P" in sents:
                prio = random.choices(["normal", "low"], weights=[30, 70])[0]
            else:
                prio = random.choices(["high", "normal", "low"], weights=[8, 60, 32])[0]
            if prio == "urgent" and random.random() < 0.4 and not subj.lower().startswith("urgent"):
                subj = "URGENT - " + subj
            plan = random.choices(["Free", "Starter", "Business", "Enterprise"], weights=[14, 26, 40, 20])[0]
            low = body.lower()
            if "enterprise customer" in low or "we're on enterprise" in low or "on enterprise" in low:
                plan = "Enterprise"
            elif "business plan" in low or "from business to starter" in low:
                plan = "Business"
            prev_subjects.append((ticket_id, subj))
            out.append({"ticket_id": ticket_id, "created_at": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "channel": ch,
                        "priority": prio, "customer_plan": plan, "subject": subj, "body": body})
            asp = [{"aspect": ASPECTS[a][0], "sentiment": SMAP[s]} for a, s in labels.items()]
            items.append({"id": f"t{i:04d}", "text": body, "is_feedback": True, "aspects": asp, "overall": overall})
        else:
            if not noise_pool:
                noise_pool = NOISE[:]
                random.shuffle(noise_pool)
            s_t, b_t = noise_pool.pop()
            ref_id, ref_subj = prev_subjects[-1] if prev_subjects else ("SUP-48100", "Login issue")
            ctx = Fill(tid=ref_id, subj=ref_subj, first=random.choice(FIRST).lower(), first2=random.choice(FIRST))
            subj = s_t.format_map(ctx)
            body = b_t.format_map(ctx)
            out.append({"ticket_id": ticket_id, "created_at": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "channel": "email", "priority": "normal", "customer_plan": random.choice(["Free", "Starter", "Business"]),
                        "subject": subj, "body": body})
            items.append({"id": f"t{i:04d}", "text": body, "is_feedback": False, "aspects": [], "overall": "neutral"})

    with open("input.json", "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    labels = {
        "dataset": "support_tickets_json",
        "domain": "B2B project-management SaaS",
        "format": "JSON support-desk ticket export (array of ticket objects; feedback text is the body field)",
        "input_file": "input.json",
        "taxonomy": [{"aspect": n, "description": d} for n, d in ASPECTS.values()],
        "items": items,
    }
    with open("labels.json", "w", encoding="utf-8") as fh:
        json.dump(labels, fh, ensure_ascii=False, indent=2)
    return out, items


def verify(items):
    data = json.load(open("input.json", encoding="utf-8"))
    assert len(data) == len(items)
    for d, it in zip(data, items):
        assert d["body"] == it["text"]
    fb = [it for it in items if it["is_feedback"]]
    assert len(fb) == TARGET, len(fb)
    names = {n for n, _ in ASPECTS.values()}
    asp = Counter()
    for it in fb:
        assert 1 <= len(it["aspects"]) <= 3
        for a in it["aspects"]:
            assert a["aspect"] in names
            asp[a["aspect"]] += 1
    n = len(fb)
    top = max(asp.values()) / n
    small = sum(1 for nm in names if asp[nm] / n < 0.04)
    print(f"items in file: {len(items)}  feedback: {n}  noise: {len(items) - n} ({(len(items) - n) / len(items):.1%})")
    print("aspect counts (items mentioning):")
    for nm, c in asp.most_common():
        print(f"  {nm:28s} {c:4d}  {c / n:5.1%}")
    for nm in names - set(asp):
        print(f"  {nm:28s}    0")
    print(f"top aspect share {top:.1%} (want 18-30%), aspects under 4%: {small} (want >=2)")
    ov = Counter(it["overall"] for it in fb)
    print("overall:", {k: f"{v} ({v / n:.0%})" for k, v in ov.most_common()})
    asent = Counter(a["sentiment"] for it in fb for a in it["aspects"])
    print("aspect-level sentiment:", dict(asent))
    multi = sum(1 for it in fb if len(it["aspects"]) > 1)
    print(f"multi-aspect items: {multi} ({multi / n:.0%})")
    wc = [len(it["text"].split()) for it in fb]
    print(f"words per item: min {min(wc)} max {max(wc)} mean {sum(wc) / n:.0f}")
    # near-duplicate check (token-set Jaccard on body, greetings/signoffs included)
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
    _, its = build()
    verify(its)
