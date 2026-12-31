# Staff sign-in with AccessLobby

Staff can sign in to ERPNext with their AccessLobby account, beside their password. AccessLobby is the companies' own sign-in service. Off until **AccessLobby Settings** is ticked. It covers staff only: customers of the shops are not touched by it.

ERPNext's own Social Login Key cannot be used for AccessLobby: it sends no PKCE proof, which AccessLobby demands, and it finds people by email address, which AccessLobby forbids. Why it lives in the store app: CETECH-ERPNext ADR-0015.

## What a member of staff does

1. Once: sign in with the password as always, open `/signin/accesslobby`, press **Connect my AccessLobby account**, and sign in at AccessLobby. It asks for the password there even if you are signed in already.
2. From then on: **Login with AccessLobby** on the sign-in page.
3. `/signin/accesslobby` also signs out, here and of AccessLobby, and disconnects.

The password goes on working, unless the site has **Staff Sign In Only with AccessLobby** (below). The Administrator, website users and switched-off users can only use, or be refused by, the password page.

## Back to the page they wanted

Whoever opens a page while signed out comes to that page after signing in, with its whole address: the filter of a list or the shop on a product's page stays. Without such a page they land where their password would have led them.

This also holds when a sign-in comes to nothing. There are 30 minutes to finish one, as long as the link in AccessLobby's own email works. After a sign-in that was late, stopped, refused or met an outage, **Try again** and **Sign in with your password** both lead on to the wanted page, for up to 8 hours and only in the same browser. Somebody who has yet to connect their account does that first and goes on with **Back to work**.

A person whom nobody has let in yet gets the button **Ask to be let in**, if **Where to Ask for Access** is filled in. It opens in another tab, so that **Try again** is still there after the yes.

## Only with AccessLobby

**Staff Sign In Only with AccessLobby** in AccessLobby Settings closes every other way in for staff: the password, a link by email, a password that was just reset. It is off until a System Manager ticks it.

- The **Administrator** and customers keep their password. So does everybody under **Staff Who May Still Use a Password**: one or two people who can come in while AccessLobby does not answer.
- The sign-in page says so, leads on to AccessLobby, and has **Use a password instead** for those few.
- Whoever is signed in with a password at that moment stays in until that session ends. To end it sooner, use Sessions on their User. Keys of programs (API keys) go on working: they open no session.
- Somebody who may impersonate a user still can.

It can be ticked only by a System Manager who has connected their own AccessLobby account, once the settings above it are saved and AccessLobby answers. So the Administrator cannot tick it, and nobody can lock everybody out with a wrong address. While it is ticked those settings cannot be changed.

**A person with no connection yet** has no password to connect with, so a System Manager gives them a joining link: AccessLobby Settings, *Staff Not Connected Yet*, **Make a joining link**. The person opens it, reads whose login it is, signs in at AccessLobby with their password there, and is in. The link works once, for 24 hours; a newer one replaces it. It is spent only when it worked, so somebody who has not been let in at AccessLobby yet can use the same link after the yes. Whoever holds it gets into that login: hand it to that person alone. The User's page records who made one and when. Only a digest is kept; a link lost with the cache is made again.

**Before ticking it**: let every person in at AccessLobby (a grant), look at the list *Staff Not Connected Yet*, and see that somebody has the Administrator's password.

**When AccessLobby does not answer**: open the sign-in page, **Use a password instead**, sign in as Administrator, take the tick away and save. All passwords work again at once. That needs no answer from AccessLobby.

## What always holds

- No user is ever made through AccessLobby, and no role is given by it. What a person may do stays with their ERPNext User.
- One person, one user, joined by AccessLobby's lasting person number (**AccessLobby Link**), never by email address. A changed email address changes nothing. A System Manager can delete a link; its sessions end.
- Only a person whom AccessLobby lets into this application, with a confirmed email address, gets in.
- **ERPNext's own second sign-in step is not asked on this route.** If it is turned on in System Settings, it guards the password only; AccessLobby's own steps guard the other.
- ERPNext's allowed hours and allowed addresses for a user still count.

## How long a session lasts

Up to 12 hours, and at most 2 hours without use, or less when AccessLobby says so. While the person works, the Bridge asks AccessLobby at most every 30 seconds whether the session still stands, so taking away a person's access there ends their session here within about 30 seconds. A sign-out at AccessLobby ends it at once. Sessions opened with a password are never asked about.

If AccessLobby does not answer, people work on for up to 90 seconds after the last good answer. Then they see "Your Sign-In Cannot Be Confirmed" until it answers, with **Try again** for the same page, or sign out and use the password. An AccessLobby that gives only the older kind of receipt allows about 15 minutes; **Test the connection** says so.

Unticking the setting ends every session opened with AccessLobby. Password sessions go on.

## Set it up on a site (System Manager)

1. Open **AccessLobby Settings**. Under *Addresses to Register at AccessLobby* are the three addresses of this site. They follow the site's `host_name`, which must be right first.
2. Register the application at AccessLobby with exactly those three addresses, one registration for each site, access only by grant. They cannot be changed there after activation. Another person has to approve it.
3. Fill in the sign-in service, the API and the client ID; the client secret only if AccessLobby gives one, typed there and nowhere else. Save, then **Test the connection**.
4. At AccessLobby, let the staff in who should use it. **Where to Ask for Access** takes the address of AccessLobby's page where a person asks for that, `/apps/enter/` and this site's client ID on AccessLobby's website; empty means no button.
5. Tick **Let Staff Sign In with AccessLobby**. Try with one person: connect, sign out, sign in, sign out at AccessLobby.

Staging first. Production has its own registration, its own client ID and other addresses, and needs Frank's word.

To go back: untick it. The links stay for the next time.

## When something is wrong

A page that refuses shows a reference and a short reason, such as `application_entry_denied` (not let in at AccessLobby) or `not_connected`. The same reference is in the site's `accesslobby` log. Trouble with the settings or the service is also in the Error Log. Tokens and receipts are never logged.

## Data kept

- **AccessLobby Link**: the user, AccessLobby's person number and sign-in number, the dates.
- **AccessLobby Session**: the user, how the session stands and why it ended, and AccessLobby's receipt, encrypted, removed when the session ends. Cleared after 30 days (Log Settings).

## For developers

Code: `cetech_commerce_bridge/signin/` (its head comment is the map). `client.py` is the only file that calls AccessLobby. Tests: `tests/test_sign_in.py`; no service is reached. The contract is AccessLobby's `docs/integration-contract-v0.1.md`. The addresses below `/signin/accesslobby` are registered there: never rename them.

Tried on 24 December 2026 against AccessLobby's own code run locally (its Keycloak set-up and its API): connecting, signing in, the refusals, sign-out from both sides, access taken away, an outage. Walked again on 27 December in a browser, each time with an address that has a query: refused and then let in, 31 minutes late, stopped, not connected yet, an outage during a sign-in and during work, a session ended while working. On 31 December, only with AccessLobby: a password refused, the Administrator let in, a joining link used once on a phone's width, an outage and the way back.

On staging since the same day, against AccessLobby's staging: the owner connected an account, signed out and signed in again. Not yet tried there: an account without a grant, and a sign-out of all apps at AccessLobby. On that day AccessLobby's production still gave the older receipt (about 15 minutes a session): look again before production is set up.
