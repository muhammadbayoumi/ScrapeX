# ScrapeX — Privacy Policy

*Last updated: 2 January 2027*

ScrapeX is a Chrome extension and a companion program, **ScrapeX-Engine**, that
run on your own computer. This policy describes every piece of data either of
them touches, and it is short because there is not much to describe.

---

## The short version

**ScrapeX has no servers.** There is no ScrapeX account, no ScrapeX database in
the cloud, and nowhere for your data to be sent to us — because there is no
"us" to send it to. Everything the extension collects is written to a file on
your own machine, and the only place it ever travels to is **your own Google
Drive**, when you ask for a backup, the exchange-rate sheet or the diesel sheet.

**We collect nothing.** Not analytics, not crash reports, not usage counts, not
your email address. The extension contains no telemetry of any kind.

---

## What is stored, and where

| What | Where it lives | Who can read it |
|---|---|---|
| The pages and prices you collect | A SQLite database in your user folder | You |
| Your settings and preferences | The same database | You |
| Backups you ask for | **Your** Google Drive, in a folder ScrapeX creates | You |
| Your Google sign-in token | Held by **Chrome**, not by ScrapeX | Chrome, and Google |
| The accounts you have signed in with — name, address, picture | Chrome's own storage on **this computer**, so the Profile list survives closing the panel | You |
| Your appearance choice — light or dark, and which palette | This computer, in the browser's own storage | You |
| The time zone dates are shown in | The same | You |
| The address of your local engine — `127.0.0.1:8000` unless you change it | The same | You |
| The spreadsheet you chose for exports — its name, its link, and Google's id for it | The same | You |
| The spreadsheet holding your Excel add-in's configuration, if you open the Console — its name and id. ScrapeX changes one cell in it to record the version of the sheet you published | The same | You |
| The exchange-rate sheet, if you create it on the Finance page — Google's id for it, its link, the account that made it, how far it is written and when, the newest rate it wrote, the published link you pasted and when ScrapeX last checked it, whether it keeps itself up to date, and the latest update's progress to Excel | The same | You |
| The diesel sheet, if you create it in the Console — the same as the exchange-rate sheet's, with how many rows and countries it wrote, the engine's last answer about the diesel prices and the latest update's progress to Excel | The same | You |
| How each source's table is arranged on the Data page — visible features, grouping, nesting, English or Arabic names, rows per product and column widths | This browser's storage for the extension | You |

Nothing in that table leaves your computer unless you press a button that says
it will.

**The exchange-rate sheet and the diesel sheet are the only things you may publish
from ScrapeX.** The exchange-rate sheet's
job is to be read by your RateX Excel add-in, which reads it without signing in,
so the add-in needs the sheet published to the web: anyone holding its link can
read it. ScrapeX does not publish it for you. You publish it in Google Sheets
(File › Share › Publish to web) and paste the link Google gives you into the
Finance page. ScrapeX then reads that link the way the add-in does, without your
Google cookies or sign-in: when you press Save, after every write, and once an
hour while the switch below is on. It keeps the link only if the sheet's rates
are there. The sheet holds the central banks' own published exchange rates and
nothing about you. Turn on **Keep the sheet up to date** and Chrome wakes ScrapeX
once an hour while it is open to write any new rates from your engine into it;
turning the switch off stops that. Stopping publishing in Google Sheets makes
the link stop answering, and deleting the sheet in Drive removes it.

The diesel sheet works the same way from the Console, for the add-in's Diesel
button. It holds each country's published diesel prices and nothing about you.
You publish its T_DIESEL tab and paste the link into the Console, and ScrapeX
reads that link without your cookies, when you press Save, after every write,
and once a day while its switch is on. That switch, **Keep the diesel sheet up
to date**, wakes ScrapeX once a day to rewrite the tab when the prices in your
engine changed.

While an update is on its way to Excel, ScrapeX reads the two sheets' published
links and the config sheet's published link every 5 minutes without signing in.

**The accounts list is a list, not a keyring.** It holds no password and no
sign-in token: those are Chrome's, and a token is obtained fresh each time one
is needed. Removing an account from the Profile page erases its row here
immediately.

---

## Google sign-in, and what it is for

Signing in with Google is **optional**. ScrapeX works without it; you simply
cannot back up to Drive until you do.

When you sign in, Chrome — not ScrapeX — obtains and holds the access token.
ScrapeX asks Chrome for it when it needs to make a request and never writes it
to disk. Signing out, or removing ScrapeX's access from your
[Google Account permissions page](https://myaccount.google.com/permissions),
revokes it immediately.

### The permissions ScrapeX asks for, and why each one

| Permission | Why |
|---|---|
| `userinfo.email`, `userinfo.profile` | To show which account is signed in — your name, address and picture, on the panel's own Profile page. Nothing is sent anywhere. Since the Profile page can list more than one account, these details are kept on **this computer** so the list survives closing the panel; see the table above. |
| `drive.file` | To create and update **only the files ScrapeX itself creates**. Google enforces this per file: ScrapeX is structurally unable to read the rest of your Drive, whether or not it wanted to. It is also what a future export to Google Sheets will use — a sheet ScrapeX creates, or one you hand it yourself. |

ScrapeX never asks for full Drive access, never reads your mail, and never
touches a file it did not create or that you did not explicitly hand it.

---

## What ScrapeX does on the web

The engine fetches the public web pages of the sites **you** add, in order to
read the information you asked it to collect. It identifies itself in its
request headers, honours each site's requested crawl delay unless you change
that setting, and does not attempt to sign in to any site or read anything
behind a login.

### Every other address ScrapeX contacts

Besides the sites you add, the extension can reach only the addresses below.
Each is narrowed to a single path rather than a whole host: an extension that may
read all of `googleapis.com` can read a great deal more than the name on your
account.

| Host | What for |
|---|---|
| `raw.githubusercontent.com/muhammadbayoumi/mbiX-hub` | Reading one small file that says which engine version is the newest. Narrowed to that one repository, so the extension cannot read anything else on GitHub even by mistake. It is fetched exactly as any browser fetches a public page, and the request carries no information about you at all. |
| `oauth2.googleapis.com/revoke` | Ending your session when you press Sign out. This is what makes signing out mean it: ScrapeX asks Google to cancel its own access, rather than only forgetting the key on this computer. Nothing is sent but the key being cancelled. |
| `www.googleapis.com/oauth2/v3` | The name, address and picture of the signed-in account, and nothing else. |
| `www.googleapis.com/drive/v3` | Finding, listing and downloading your backups. **Only files ScrapeX itself made.** The permission it holds is Google's `drive.file`, which grants access to files an app created and to files you hand it yourself — never to the rest of your Drive. ScrapeX cannot see, list or open a document it did not create, and no setting inside ScrapeX can change that: it is a limit Google enforces, not a promise ScrapeX keeps. |
| `www.googleapis.com/upload/drive/v3` | Sending a backup up. The upload is resumable and reports its progress, which is why it is a separate address from the one above. |
| `sheets.googleapis.com/v4` | Writing your exported rows into a spreadsheet. The same `drive.file` limit applies: a spreadsheet ScrapeX made, or one you chose for it, and no other. ScrapeX does **not** hold Google's `spreadsheets` permission — the one that would let an app read and edit every spreadsheet you own. |

When you open a record, its pictures load from the address the site published them at.

The engine itself talks to the sites you added, and to `127.0.0.1` — which is
your own computer.

---

## What ScrapeX never does

- It does not send your collected data anywhere except your own Google Drive,
  and only when you ask.
- It does not report anything about you, your machine, or your usage to anyone.
- It does not sell, share, or transfer data to any third party. There is no
  third party.
- It does not use your data to train anything.
- It does not include advertising or trackers of any kind.

---

## Deleting your data

Because everything is on your own machine, deleting it is entirely in your
hands:

1. **The collected data** — ScrapeX → Settings → Storage → *Start fresh*, or
   simply delete the database folder. ScrapeX will tell you exactly where it is.
2. **Backups in Drive** — delete the *ScrapeX backups* folder from your Google
   Drive like any other folder.
3. **Google access** — remove ScrapeX from your
   [Google Account permissions](https://myaccount.google.com/permissions).
4. **The extension itself** — remove it from `chrome://extensions`. The engine
   is removed from Windows' *Apps & features* like any other program.

Nothing survives those four steps, because there is nowhere else for anything
to be.

---

## Children

ScrapeX is a tool for collecting and comparing published business data. It is
not directed at children and collects nothing about anyone who uses it.

---

## Changes to this policy

If this policy changes, the new version replaces this page and the date at the
top changes with it. Every version is public at
[github.com/muhammadbayoumi/mbiX-hub](https://github.com/muhammadbayoumi/mbiX-hub),
including its full history.

---

## Contact

Questions, problems and requests: see [Support](support.md).
