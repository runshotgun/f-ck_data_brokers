# f*ck_data_brokers.py

[![Tests](https://github.com/gary23w/f-ck_data_brokers/actions/workflows/tests.yml/badge.svg)](https://github.com/gary23w/f-ck_data_brokers/actions/workflows/tests.yml)
[![Stars](https://img.shields.io/github/stars/gary23w/f-ck_data_brokers?style=flat)](https://github.com/gary23w/f-ck_data_brokers/stargazers)
[![Forks](https://img.shields.io/github/forks/gary23w/f-ck_data_brokers?style=flat)](https://github.com/gary23w/f-ck_data_brokers/forks)
[![License](https://img.shields.io/github/license/gary23w/f-ck_data_brokers)](LICENSE)
[![Last commit](https://img.shields.io/github/last-commit/gary23w/f-ck_data_brokers)](https://github.com/gary23w/f-ck_data_brokers/commits/main)

[![Join the Agent Garrett Discord](https://img.shields.io/badge/Discord-Join%20Agent%20Garrett-5865F2?logo=discord&logoColor=white)](https://agent.garrettstimpson.ca/discord)

> **Free and open source, for anyone to use. By using it you accept the [policy](policy.md):** you send the letters and you are responsible for them. The people who make this tool are not responsible for how anyone uses it.

I remove people's data from data brokers. It is one of my main part-time jobs, and it has been a wild ride.

All I want to do is help people. In the world of AI, that has become next to impossible. From where I sit, data brokers have ramped up production almost 1000x since GPT-4 came out. Every scraper got smarter, every profile got fatter, and every "people search" site got a hundred cousins.

Then it hit me: I do not have a trillion dollars. By my rough estimate that is what it would cost in compute to clean up everyone's data for them, properly and automatically. I cannot do it for everyone.

I am fed up with what everyone is put through. So here is my response:

**`f*ck_data_brokers.py`**

One Python file. No dependencies. Free. It runs on your computer, keeps your details on your computer, and makes data brokers delete you.

## Star this repository

Every star is one more person these companies have to answer. The more stars, the sooner they learn their lesson.

It costs you one click. It costs them a compliance department.

## The platinum option: let Agent Garrett do it

This tool is free and always will be. It is also work: nearly 900 companies, their excuses, their forms, their silence, and then next month they collect you again.

[Agent Garrett](https://agent.garrettstimpson.ca/remove) is the service I built to do all of it for you. Set it and forget it (you can do it for free with this tool if you cannot afford the subscription!).

**Persistence is guaranteed.** Agent Garrett does not get bored, does not get tired and does not take "use our form" for an answer. A broker can stall a person. It cannot outlast a machine that never stops asking, and that is how removal happens: not with one letter, but with the one that never stops coming.

## Who these people are

Data brokers are companies you have never heard of. They collect your name, your address, your phone number, your relatives and your habits, without asking. They sell all of it to anyone with a credit card. Then they write "we value your privacy" at the bottom of the page and expect you to keep a straight face.

More than 700 of them signed a government registry admitting, in writing, that selling people is their business. That makes them very easy to find.

## What this does to them

1. Gets the list of registered data brokers. All 600 and more.
2. Writes each one a real legal deletion and opt-out letter in your name, quoting the law where you live.
3. Sends the letters from your own free mailbox, or hands them to you ready to send.
4. Reads what they write back and tells you which excuse it is and what to answer.
5. Chases the ones that go quiet and tells you where to file a complaint about the ones that refuse.

The tool is rude about data brokers. The letters are not. They are firm, correct and legal, because the goal is to leave a broker with nothing to hide behind.

## What you need

- Python 3.8 or newer. Check with `python --version`. If you do not have it, get it free from [python.org](https://www.python.org/downloads/).
- An email address. A free one is fine.

That is all. No account, no subscription, no AI required.

## Use it without AI

Download the ZIP (the green **Code** button, then **Download ZIP**), unzip it, open a terminal in that folder, and run:

```
python fuck_data_brokers.py
```

You get a menu. Go down the list:

1. **Set up or edit your details.** Enter your name and email and choose the jurisdiction for your request. You can also provide [other emails brokers may know](#can-i-use-hide-my-email-for-broker-replies), a city, town or village, a county or other region, and a country or territory.
2. **Get the list of data brokers.**
3. **Write the deletion letters.** It writes 20 at a time.
4. **Send them.** See below.
5. Come back when a broker answers, and pick **A broker answered. What now?** Paste the reply. It tells you what they are up to and writes your answer.
6. Now and then, pick **Chase the quiet ones**. They will be quiet. They are counting on you giving up.

In menu option 2, choose a geographic region to list its brokers, or select all brokers. Entries without recorded regional coverage have their own option.

Every menu item is also a command, if you prefer: `python fuck_data_brokers.py --help`.

`list` shows every request on one line: its reference, when it went, where it stands, the company, and the company's own number for it once a reply gives one. A follow-up or a complaint that quotes their number shows the request reached them. To share the list, `list --hide` leaves out the companies and their numbers.

**Or install it** with pip, lists included:

```
pip install fuck-data-brokers
```

Then type `fuck-data-brokers` wherever this page says `python fuck_data_brokers.py`. Update with `pip install -U fuck-data-brokers`.

## Sending the letters, for free

You do not need to pay for an email service. Pick whichever is easier.

**The send page (no setup at all).** After writing letters, the tool gives you a page called `send.html`. Open it in your browser. Each letter has a button that opens it in your email, already addressed and written. Press send. Next. If the button does not open your email, the page also has copy buttons for the address, the subject and the letter. When you are done, run `python fuck_data_brokers.py sent all` so the clock starts.

**Let the tool send them.** Run `python fuck_data_brokers.py send`. It knows the servers for Gmail, Yahoo and iCloud. For other providers, enter the sending server when asked. You can include a port, for example `127.0.0.1:1025`. Use your provider’s *app password*. By default the tool forgets it when it exits.

### Proton Mail Bridge and custom servers

Run `python fuck_data_brokers.py setup --mail bridge` to save the servers and usernames shown in Bridge. The defaults are SMTP at `127.0.0.1:1025` and IMAP at `127.0.0.1:1143`, both using STARTTLS. Match the ports and connection modes in [Bridge settings](https://proton.me/support/comprehensive-guide-to-bridge-settings). Use the password Bridge generates. If certificate verification fails, export Bridge’s TLS certificate and choose its PEM file inside your home directory in setup. For a certificate stored elsewhere, set `FDB_MAIL_CA_FILE`. Keep the private key separate. The tool checks the server’s name and certificate before login.

For other providers use `setup --mail smtp`. Choose `ssl` for TLS from the first byte or `starttls` to upgrade before login. Server settings go in `mail.json` beside your records. To let scheduled runs sign in, add `--remember` to either setup command. Passwords go to Windows Credential Manager, macOS Keychain or Linux Secret Service (requires `/usr/bin/secret-tool`). If the password manager is unavailable, use environment variables. Run `setup --mail clear` to remove saved settings and credentials.

Environment variables take precedence. Both `FDB_SMTP_` and `FDB_IMAP_` accept `HOST`, `PORT`, `SECURITY`, `USER` and `PASS` as suffixes. For example, use `FDB_IMAP_HOST=127.0.0.1`, `FDB_IMAP_PORT=1143`, and `FDB_IMAP_SECURITY=starttls`. IMAP otherwise defaults to TLS on 993 and can reuse the SMTP login. `FDB_MAIL_CA_FILE` adds a trusted certificate for these two connections. Saved passwords are tied to the configured server settings.

A separate mailbox can keep replies out of your main inbox. [Using Hide My Email or another alias?](#can-i-use-hide-my-email-for-broker-replies)

### Microsoft 365 or Outlook with Microsoft Graph

Run `python fuck_data_brokers.py setup --mail graph` with the client ID of your own [public client app registration](https://learn.microsoft.com/en-us/entra/identity-platform/scenario-desktop-app-registration). Enable public client flows. Use delegated `User.Read`, `Mail.Send` and `Mail.Read` permissions. Enter your tenant ID or use `common` for a registration that accepts your account type.

Run `send` or `inbox` and follow the [Microsoft device sign-in](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-device-code) prompt. The primary signed-in mailbox must match your first address in setup. Use `setup --mail graph --remember` to request offline access and keep a refresh token in your system password manager. For unattended runs you can also supply a current `FDB_GRAPH_ACCESS_TOKEN`. No mailbox password is needed.

API inbox checks cover the Inbox folder and use read-only operations. The same sender and request checks apply as with IMAP. A provider accepting a message starts the reminder clock. It does not prove delivery. If the connection fails during submission, check Sent before retrying. OAuth is available from the CLI only.

### Gmail with Google sign-in

Enable the Gmail API in your own Google Cloud project and create a [desktop OAuth client](https://developers.google.com/identity/protocols/oauth2/native-app). Set `FDB_GMAIL_CLIENT_SECRET` from that client and enter its client ID when you run `python fuck_data_brokers.py setup --mail gmail`. Open the printed sign-in URL in a browser on the same computer. The tool requests Gmail send and read-only permissions and checks that you signed in to your first setup address.

Without `--remember`, sign-in happens during `send` or `inbox`. Add `--remember` to the setup command to store a refresh token for scheduled runs. Keep the desktop client secret available in the environment for token refresh. A current `FDB_GMAIL_ACCESS_TOKEN` also works for unattended runs.

### Send through SimpleLogin

Use the mailbox that owns the alias as your first email in setup. Mark it reply-only and give the addresses brokers know if you want to keep that mailbox out of the letter. Otherwise the letter still lists it for lookup.

1. Set `FDB_SIMPLELOGIN_API_KEY` to your [SimpleLogin API key](https://app.simplelogin.io/dashboard/api_key). Keep it out of command arguments and chat.
2. Run `python fuck_data_brokers.py setup --simplelogin auto` to create one random alias per broker when sending. To reuse a particular alias, replace `auto` with its numeric ID. Use an enabled alias that forwards only to your configured mailbox. In automatic mode make it your default SimpleLogin mailbox.
3. Run `send` or `auto --send`. SimpleLogin creates or reuses the broker contact and relays your message through its [reverse alias](https://simplelogin.io/docs/getting-started/send-email/). This requires a plan with sending enabled. A failed lookup leaves the letter queued. Forwarded replies with an unfamiliar sender need manual review with `reply`.

Draft files still address the broker directly. Use the CLI to send through SimpleLogin. To resume direct sending, run `setup --simplelogin off`. Local alias IDs are retained for reuse. No aliases are deleted.

## Put it on a schedule

One command does everything that needs no decision from you:

```
python fuck_data_brokers.py auto
```

It refreshes the broker list, writes the next 20 letters, writes reminders for brokers that are late, and rebuilds your send page. Run it as often as you like; it never writes to the same broker twice. Add `--send` and it also sends, using a saved mail credential or the app password in the `FDB_SMTP_PASS` environment variable.

Run it once a week and the whole list is covered in a few months without you thinking about it. On Linux or macOS, add a line to your crontab. On Windows, create a weekly task in Task Scheduler that runs the same command.

```
0 9 * * 1  python3 /path/to/fuck_data_brokers.py auto
```

It can read the replies too. `python fuck_data_brokers.py inbox`, or `auto --inbox`, signs in to your mailbox with the same app password, only looks, and acts only on mail from the broker's own domain that names your request. This fork also reads a reply in the thread of your letter and a receipt that names a privacy request (see `fork/README.md`). No app password? Paste each reply into `reply`.

A broker that reports a successful opt-out may still hold your information. The request list shows **opted out, deletion unconfirmed** separately. That finishes an opt-out form like [OpenPeopleSearch’s](https://openpeoplesearch.com/Consumer). An email request for deletion still gets a reminder if the broker never confirms deletion.

## When a broker says "use our form"

Some will not act on an email. They want you on their web form, behind a CAPTCHA, because a company that scrapes the internet with bots would like to be sure you are not a bot.

Run `python fuck_data_brokers.py forms`. You get a page with a link to each broker's own form and copy buttons for exactly what to paste. You fill it in, you do the CAPTCHA, you press submit. Then tell the tool: `python fuck_data_brokers.py sent req-1a2b3c4d`.

When `list` says **form sheet written, not submitted**, run `forms --limit 0` to see the forms already waiting. `send` only sends email. `sent all` leaves forms alone, so record each submitted form by its reference.

Before you open one, `python fuck_data_brokers.py checkform req-1a2b3c4d` reads the form and tells you what it would take from you: what is required, what you can leave empty, and whether it insists on anything your letter never gave them, like a phone number, street address, birthday or ID. It reads the page only from the broker's own website or a known privacy form service (OneTrust, Google Forms and the like), with no cookies and nothing about you, and fills in nothing. When a reply says "use our form" and links to it, that link is the one kept.

If your network requires an HTTPS proxy for a site, the tool skips that form check. It cannot verify which address the proxy would contact. You can still open the form yourself.

### What if the form or verification link fails?

Use the reference from `list`. If the form fails or a verification link has expired, ask for a working link or another way to finish by email.

```
python fuck_data_brokers.py formproblem req-1a2b3c4d broken
```

Leave optional fields blank. If a form requires your street address, phone number or other personal details you want to keep private, decline them.

```
python fuck_data_brokers.py formproblem req-1a2b3c4d details
```

`checkform` only reads the page. `formproblem` takes the form off the waiting list and drafts one follow-up to the broker using the original reference. Review it on the send page. It goes out with `send` or a scheduled `auto --send`. Use `skip REF` to cancel the draft and restore the previous status.

If you have no working email thread, the request goes on hold. Nothing is sent or marked submitted. Check the broker’s own privacy page for another way to reach them. When you are ready to try again, run `formproblem REF retry`.

### What if the form requires ID?

If a form demands a photo of your ID, close the tab. They sell personal data. They are not getting more of it from you.

Then tell the tool, so the request does not die there:

```
python fuck_data_brokers.py noid req-1a2b3c4d
```

The request carries on in writing without the form. See [What happens when I refuse to send ID?](#what-happens-when-i-refuse-to-send-id)

## Use it with your AI

The tool is also an MCP server, so an AI assistant that supports MCP can do the boring part for you. Add this to your AI app's MCP settings, with the real path to the file:

```json
{
  "mcpServers": {
    "fuck_data_brokers": {
      "command": "python",
      "args": ["/path/to/fuck_data_brokers.py", "mcp"]
    }
  }
}
```

Then say: *"Use fuck_data_brokers to get me deleted from data brokers."*

Your AI will ask who you are, fetch the broker list, write the letters, read the replies you give it, and write the answers. It is told to ask you before sending anything, never to invent your details, never to send an ID, and never to click a link from a broker.

If your AI has a browser, it can fill in a broker's form while you watch. You still do the CAPTCHA and press submit yourself.

They used AI to build a file on you. Use AI to make them delete it.

## What the excuses mean

| They say | It means | The tool does |
|---|---|---|
| "Your data has been deleted" | They say it is done | Closes the request |
| "We found no records" | They hold nothing on you | Closes the request |
| "We received your request" | A robot said hello | Keeps the clock running |
| "Please send your ID" | A seller of personal data wants more personal data | Writes a refusal |
| "Use our form" | They prefer a CAPTCHA to a letter | Puts it on your forms page |
| "Click this link to confirm" | Maybe real, maybe not | Tells you to check where the link goes; never clicks it |
| "We need more details" | Same trick, different wording | Writes a refusal |
| "We cannot process this" | They refused and hoped you would go away | Writes one answer, then a final notice |

A broker that refuses twice gets a final notice with seven days to act. After that, the tool tells you which privacy regulator takes complaints for your law and how to file. Regulators read those.

## What it will never do

- Send your street address, your birthday or your ID.
- Click a link in a broker's email.
- Get past a CAPTCHA for you.
- Write to a broker twice with the same request.
- Tell you that you are deleted when all it knows is that a letter was sent.

## Where it works

Pick where you live in setup. The tool uses that choice to select local brokers and the wording of your request. Places marked **privacy policy** let you reach those brokers with a general request while local rights and complaint routes are still being checked.

| You live in | The letter quotes | Who takes complaints |
|---|---|---|
| California | California Consumer Privacy Act | California Privacy Protection Agency |
| New Jersey | New Jersey Data Privacy Act | New Jersey Division of Consumer Affairs |
| Virginia | Virginia Consumer Data Protection Act | Virginia Attorney General |
| Minnesota | Minnesota Consumer Data Privacy Act | Minnesota Attorney General |
| Nebraska | Nebraska Data Privacy Act | Nebraska Attorney General |
| New Hampshire | RSA 507-H, Expectation of Privacy | New Hampshire Attorney General |
| Oregon | Oregon Consumer Privacy Act | Oregon Department of Justice |
| Delaware | Delaware Personal Data Privacy Act | Delaware Department of Justice |
| Montana | Montana Consumer Data Privacy Act | Montana Office of Consumer Protection |
| Iowa | Iowa Code chapter 715D | Iowa Attorney General |
| Texas | Texas Business and Commerce Code chapter 541 | Texas Attorney General |
| Utah | Utah Consumer Privacy Act | Utah Division of Consumer Protection |
| Indiana | Indiana Code article 24-15, Consumer Data Protection | Indiana Attorney General |
| Kentucky | KRS 367.3611 to 367.3629 | Kentucky Attorney General |
| Maryland | Maryland Online Data Privacy Act | Maryland Attorney General's Consumer Protection Division |
| Rhode Island | Rhode Island Data Transparency and Privacy Protection Act | Rhode Island Attorney General |
| Colorado | Colorado Privacy Act | Colorado Attorney General |
| Connecticut | Connecticut Data Privacy Act | Connecticut Attorney General |
| Tennessee | Tennessee Information Protection Act | Tennessee Attorney General |
| Another US state | Your state's privacy law | Your state attorney general |
| Canada, outside Quebec | PIPEDA | Office of the Privacy Commissioner of Canada |
| Quebec | Law 25 | Commission d'accès à l'information |
| European Union, Norway, Iceland or Liechtenstein | GDPR, Articles 17, 19 and 21 | Your national data protection authority |
| United Kingdom | UK GDPR, Articles 17, 19 and 21 | Information Commission's Office (ICO) |
| Brazil | LGPD, Article 18 | ANPD |
| Australia | Privacy Act 1988, Australian Privacy Principles 7 and 11 | Office of the Australian Information Commissioner |
| New Zealand | Privacy Act 2020, information privacy principles 3A, 6, 9, 10 and 11 | Office of the Privacy Commissioner |
| Switzerland | Federal Act on Data Protection, Articles 25, 30 and 32 | Federal Data Protection and Information Commissioner |
| Mexico | LFPDPPP, Articles 7 and 24 | Secretaría Anticorrupción y Buen Gobierno |
| South Africa | POPIA, sections 11 and 24 | Information Regulator |
| Japan | Act on the Protection of Personal Information, Articles 27 and 35 | Personal Information Protection Commission |
| Chile | Law 19.628, Articles 3, 4 and 12 | A civil court (Chile's data protection agency starts in October 2027) |
| Argentina | Law 25,326, Articles 16 and 27 | Agencia de Acceso a la Información Pública |
| Colombia | Law 1581 of 2012, Articles 8 and 15 | Superintendencia de Industria y Comercio |
| Ecuador | Organic Law on Personal Data Protection, Articles 15 and 16 | Superintendencia de Protección de Datos Personales |
| Peru | Law 29733 and its Regulation, Article 26.5 | Autoridad Nacional de Protección de Datos Personales |
| Uruguay | Law 18,331, Articles 15 and 21 | Unidad Reguladora y de Control de Datos Personales |
| Israel | Protection of Privacy Law, sections 13 and 17F | Privacy Protection Authority |
| India | Your broker's privacy policy until 13 May 2027, then the DPDP Act where it applies | The company's grievance officer first, then the Data Protection Board of India for covered grievances from that date |
| Türkiye | [Law No. 6698](https://www.kvkk.gov.tr/Icerik/6649/Personal-Data-Protection-Law), Articles 7, 11 and 13 | Personal Data Protection Board |
| South Korea | [Personal Information Protection Act](https://elaw.klri.re.kr/eng_mobile/viewer.do?hseq=62389&key=15&type=sogan), Article 37 | KISA Privacy Call Center |
| Singapore | [Personal Data Protection Act 2012](https://sso.agc.gov.sg/Act/PDPA2012?WholeDoc=1), sections 16 and 25 | Personal Data Protection Commission |
| Hong Kong | [Personal Data (Privacy) Ordinance](https://www.pcpd.org.hk/english/resources_centre/publications/files/GN_DM_e.pdf), sections 35G and 35L | Privacy Commissioner for Personal Data |
| Taiwan | [Personal Data Protection Act](https://law.pdpc.gov.tw/EngLawContent.aspx?id=5&lan=E), Articles 3, 11, 13 and 20 | The authority responsible for the broker's industry |
| Albania | [Law No. 124/2024](https://www.idp.al/wp-content/uploads/2025/08/Eng-_Law-124_2024-_On-Personal-Data-Protection.pdf), Articles 15 and 19 | Commissioner for the Right to Information and Protection of Personal Data |
| Bosnia and Herzegovina | [Law on Personal Data Protection](https://www.azlp.ba/Gradani/default.aspx?id=4702&langTag=bs-BA&pageIndex=1&template_id=149), Articles 19 and 23 | Personal Data Protection Agency |
| Kosovo | [Law No. 06/L-082](https://gzk.rks-gov.net/ActDetail.aspx?ActID=18616&langid=2), Articles 16 and 21 | Information and Privacy Agency |
| Montenegro | [Law on Personal Data Protection](https://www.azlp.me/storage/docs/zajednicka/zakoni/Zakon%20o%20zastiti%20podataka%20o%20licnosti%20-2024.pdf), Articles 15 and 44 until [19 March 2027](https://www.sluzbenilist.me/propisi/398066), then a policy request pending review | Agency for Personal Data Protection and Free Access to Information |
| North Macedonia | [Law on Personal Data Protection](https://azlp.mk/kontrolori/chpp/), Article 96 | Personal Data Protection Agency |
| Serbia | [Law on Personal Data Protection](https://poverenik.rs/zastita-podataka/kako-da-ostvarite-svoja-prava/?script=lat), Articles 30 and 37 | Commissioner for Information of Public Importance and Personal Data Protection |
| Ukraine | [Law No. 2297-VI](https://www.ombudsman.gov.ua/uk/zahist-personalnih-danih-faq), Article 8 | Ukrainian Parliament Commissioner for Human Rights |
| Moldova | [Law No. 195/2024](https://www.caa.md/sites/default/files/users-media/media-13/Cadrul%20Normativ/Legi%20%C8%99i%20HGRM/09%20RO.pdf), Articles 17 and 21 | National Centre for Personal Data Protection |
| Costa Rica | [Law No. 8968](https://www.tse.go.cr/pdf/normativa/leydeprotecciondelapersona.pdf), Article 7 | PRODHAB |
| El Salvador | [Decree No. 144](https://ace.gob.sv/documentos/decretos/decreto_144_proteccion_datos.pdf), Articles 10 and 12 | Agencia de Ciberseguridad del Estado |
| Nicaragua | [Law No. 787](https://sajurin.enriquebolanos.org/docs/G-2012-03-29.pdf), Articles 25 and 26 | Dirección de Protección de Datos Personales under Article 48. Filing service unverified |
| Panama | [Law No. 81 of 2019](https://antai.gob.pa/wp-content/uploads/2019/09/Ley-81-de-2019-Proteccion-de-Datos-Personales.pdf), Article 15 | ANTAI |
| Dominican Republic | [Law No. 172-13](https://dgii.gov.do/transparencia/marcoLegal/Documents/Leyes/172-13.pdf), Article 71 | A court through a habeas data action |
| Jamaica | [Data Protection Act, 2020](https://icta.gov.jm/wp-content/uploads/2025/10/The-Data-Protection-Act-2020-No.-7-July-10-2020.pdf), section 10 | Office of the Information Commissioner |
| Barbados | [Data Protection Act, 2019-29](https://oag.gov.bb/attachments/Data%20Protection%20Act%2C%202019-29.pdf), section 17 | Data Protection Commissioner |
| The Bahamas | [Data Protection (Privacy of Personal Information) Act](https://cdn.bahamas.gov.bs/tenant/tenantministryoffinance/documents/All%20Documents/DataProtectionAct2003-20240425052359.pdf), section 11 | Data Protection Commissioner |
| Belize | The broker's own privacy policy | No route configured in this tool |
| Guatemala | The broker's own privacy policy | No route configured in this tool |
| Honduras | The broker's own privacy policy | No route configured in this tool |
| Trinidad and Tobago | The broker's own privacy policy | No route configured in this tool |
| Guyana | The broker's own privacy policy | No route configured in this tool |
| Suriname | The broker's own privacy policy | No route configured in this tool |
| Paraguay | Privacy policy until [Law 7593/2025](https://www.bacn.gov.py/leyes-paraguayas/12924/ley-n-7593-2025-de-proteccion-de-datos-personales-en-la-republica-del-paraguay) takes effect | National Data Protection Agency once the law applies |
| Anywhere else | The broker's own privacy policy | No route configured in this tool |

**In Paraguay?** [Dateas lists graduates in Paraguay](https://www.dateas.com/es/explore/titulacion-grado-posgrado-paraguay). Its [removal form](https://www.dateas.com/es/baja_datos) asks for the exact listing URL. Article 57 of [Law 7593/2025](https://www.bacn.gov.py/leyes-paraguayas/12924/ley-n-7593-2025-de-proteccion-de-datos-personales-en-la-republica-del-paraguay) sets a 24-month delay after [publication on 27 November 2025](https://www.vouga.com.py/wp-content/uploads/2025/11/PROTECCION-DE-DATOS-PERSONALES.pdf#page=7). From 27 November 2027, new requests invoke Articles 26, 30 and 31. If an answer is inadequate, Article 51 allows only fifteen business days from that answer to file a complaint. Keep a copy and proof that you sent the request.

**In Guyana?** The tool uses the broker’s privacy policy. [Act 18 of 2023](https://officialegazette.gov.gy/publications/8c58dcd0-d965-40bc-98dc-d0d965f0bce7) requires a commencement order. We have yet to verify one.

**In the EU, UK or Brazil?** The broker list comes from US registries, because the US is where brokers are made to register. Your law still reaches them: the GDPR covers a company outside the EU that offers services to people in the EU or tracks what they do there (Article 3(2)), the UK GDPR does the same for people in the UK (Article 3(2)), and Brazil's law covers a company that processes the data of people in Brazil (Article 3). Add any broker from your own country with the `add` command.

**In India?** Choose India in setup. The tool asks for deletion and written confirmation now. From [13 May 2027](https://www.pib.gov.in/PressReleasePage.aspx?PRID=2336151), new requests also invoke sections 11 and 12 of the [Digital Personal Data Protection Act](https://www.meity.gov.in/static/uploads/2024/06/2bf1f0e9f04e6fb4f8fef35e82c42aa5.pdf) for data you previously consented to have processed. Processing outside India must be linked to offering goods or services to people in India. Some public data and other processing are exempt. The [Rules](https://www.meity.gov.in/static/uploads/2025/11/53450e6e5dc0bfa85ebd78686cadad39.pdf) allow up to 90 days to answer a grievance. The tool's 30-day reminder is just a reminder.

**In Australia?** Australian law has no general right to have your data deleted yet. The letter uses what the law does give you: Australian Privacy Principle 7.6 lets you tell a company to stop sending you direct marketing, to stop using or disclosing your details to help others market to you, and to name where it got them; it must do so free and within a reasonable period, which the regulator generally treats as 30 days. The letter also withdraws your consent, and asks the broker to destroy or de-identify what it no longer needs, which APP 11.2 requires. Most businesses with turnover of $3 million or less are outside the Privacy Act, but not one that trades in personal information without consent (section 6D(4)). A company outside Australia is covered only if it carries on business in Australia (section 5B), and many brokers on the US registries do not; for those the letter is a request, not a demand. Add any Australian broker with the `add` command.

**In California?** Use the state's own free service too: [DROP](https://privacy.ca.gov/drop/). One request there reaches every broker registered in California, and they have to check it again at least every 45 days. This tool still covers brokers registered elsewhere, and it reads and answers what brokers write back.

## Questions people ask

### Can I use Hide My Email for broker replies?

Yes, if you can send from that address and receive replies there. A new alias can keep replies separate, but a broker searching for it may miss a record filed under an older address. If the broker already knows an alias, you can give that alias without adding your main inbox.

1. In setup, enter the address you will send from and check for replies.
2. Under **Other emails brokers may have**, enter only the addresses you want the broker to look up. You can separate them with commas.
3. If the first address is new and only for these requests, answer **yes** when asked. This option appears after you enter another address.

**The broker can see both the sender and the addresses in the letter.** With only one address, the tool uses it for matching too. Review a draft before you send it.

[Apple’s Hide My Email](https://support.apple.com/en-ca/guide/iphone/iphf277f837e/ios) can forward replies. Check the **From** field when sending manually. For automatic sending, use a mailbox that lets the tool send from the address you chose over SMTP. Forwarding alone is not enough.

### Am I handing my details to brokers who never heard of me?

Sometimes, yes. That is the honest trade-off, and you should make it with your eyes open.

A deletion request has to say who you are, or the broker cannot find you. Some of the companies on the list will hold nothing on you until your letter arrives. Here is what the tool does about it:

- **What a letter includes:** your name and email address, plus any other emails and location details you supplied. You can leave the locality, region and country or territory blank. No street address, no birthday, no phone number, no ID.
- **Every letter tells the broker** not to use those details for anything except the request.
- **You choose who gets a letter.** Look before you write, write to some, leave others out:

```
python fuck_data_brokers.py find "people"
python fuck_data_brokers.py letters --match "people"
python fuck_data_brokers.py skip "advertising"
```

- **Want to avoid all app and platform entries (`app-*`, such as X (Twitter), Discord, Spotify)?** Plain `letters`, `forms` and `auto` already leave them alone, and turning them off stops new letters and forms even with `--match` (requests already sent carry on):

```
python fuck_data_brokers.py apps off
python fuck_data_brokers.py apps on
```

- **The law is on your side, up to a point.** In California, information a business collects to verify your request may be used only for that (Civil Code 1798.130(a)(7)). In the EU and UK, the general rule that data is used only for the purpose it was given for applies here too (GDPR and UK GDPR Article 5(1)(b)). Neither stops a dishonest company. Both give you something to complain about.

If you want to be careful, start with the brokers most likely to have you, such as the people-search sites, and skip the rest.

### What happens when I refuse to send ID?

The broker will try to treat that as the end of the matter. It is not.

Run `noid` with the request's reference and the tool keeps going:

1. It writes to the broker's privacy address, says you will not send an identity document, and asks them to verify you from what they already hold. At the very least it asks them to stop selling and sharing your data, which gives nothing away to the person asking.
2. If they refuse again, they get a final notice with seven days to act.
3. After that, the tool tells you which regulator takes complaints for your law and how to file.

A broker that publishes no email address and whose only form demands ID has refused you by design. For those, the tool goes straight to step 3.

One fair point for the brokers: a company with real doubts about who is asking may ask for something more to confirm it (in the EU and UK, GDPR and UK GDPR Article 12(6)). That is not the same as demanding a photo of your passport. In California, a business may not require a verified request at all for an opt-out of sale or sharing (11 CCR section 7026).

### Does it actually get me deleted?

It gets the request made properly, answered, chased and escalated. You have to take the broker's word for whether it really deleted you, and the tool says so: it reports "they say deleted", not "deleted".

For a public listing, save its URL privately and check the live page again after the broker's stated processing time. A search engine can keep showing an old snippet after the page disappears.

For **UnMask**, [a user reported](https://github.com/gary23w/f-ck_data_brokers/issues/134) that the first request went unanswered and a follow-up with the listing URL worked. They were told to allow 48 hours after confirmation. If your listing is still up, check [UnMask's current privacy options](https://unmask.com/privacy-rights/) before following up. The tool uses the registered contact. It won't forward your details to an address supplied only in a public report.

## Where your data lives

In one file, `state.json`, in a folder called `.fuck_data_brokers` in your home directory. Letters waiting to be sent are in `outbox` beside it. Nothing is uploaded anywhere. Delete the folder and it is gone.

Set **`FDB_HOME`** before running the tool to choose a different folder for your records, drafts and pages. For example, on Linux or macOS, run

```sh
export FDB_HOME="$HOME/.local/share/fdb"
python fuck_data_brokers.py status
```

In PowerShell, run

```powershell
$env:FDB_HOME = Join-Path $env:LOCALAPPDATA "fdb"
python fuck_data_brokers.py status
```

These settings last for the current shell. Put the setting in your shell profile to keep it, and set it separately for scheduled runs or an MCP server. If you already use the tool, stop any scheduled runs and move the **whole** existing folder to the new location first. An empty folder starts a fresh record and can lead to duplicate letters. Check `status` before you send again.

Use a separate folder for each person. For MCP, give each person an entry with `"env": {"FDB_HOME": "/path/to/their/folder"}`. Send each person's letters from their own mailbox.

Give `FDB_HOME` the full path of a private folder you own. Use the actual folder and leave out symbolic links, Windows junctions and `..` steps. On Linux and macOS, an existing folder you select must have group and other write permissions turned off. The tool leaves its permissions alone.

## The broker list

The list comes from official public registries, where companies have to register as data brokers:

- the [California Privacy Protection Agency](https://cppa.ca.gov/data_broker_registry/)
- the [Oregon Division of Financial Regulation](https://dfr.oregon.gov/business/licensing/data-broker-registry)
- the [Texas Secretary of State](https://texas-sos.appianportalsgov.com/data-broker-registry)

Together that is more than 700 companies. You do not have to live in any of those states to write to them. A company registered in more than one place is written to once.

You can also [search Vermont’s registry](https://bizfilings.vermont.gov/databrokersearch/Search) by name or record number. The search requires human verification. The bundled list does not yet include a Vermont import. [Vermont’s spreadsheet requirement](https://legislature.vermont.gov/statutes/section/09/062/02446) takes effect on January 1, 2027.

A job in this repository checks California's registry every hour. When a new broker registers there, it is on the list within the hour, and the commit says who it was. Oregon and Texas do not allow programs to fetch their lists, so those are downloaded by hand from the official pages and added with `update-list --from`.

The tool also fetches California's live registry when you ask for the list. A copy of everything, `brokers.json`, ships with the tool.

**Know a broker that is on no registry?** Open an issue with its name, its privacy page or privacy email, and a link showing that it sells or shares personal information. Reviewed reports go into `more_brokers.json`. Nothing gets on the list because a program guessed.

You can also add any broker for yourself:

```
python fuck_data_brokers.py add "Some Broker" privacy@somebroker.example
```

## Contributing

Two kinds of help are worth the most:

- **A place that is missing.** Adding a law is a few lines in one file: an entry in `PLACES`, the letter wording in `LAW_TEXT`, the complaint route in `REGULATOR`, and a test. Quote the law's own text and link to it. Wording from memory will not be merged.
- **A registry that is missing.** If your country or state publishes a list of data brokers, open an issue with the link. If its website allows programs to fetch the file, it can be checked every hour.

Know a broker that is on no registry? See [The broker list](#the-broker-list).

This repository looks after itself:

- **Every hour** it checks for newly registered brokers and commits them.
- **Every push and pull request** runs the tests on Linux, Windows and macOS. The tests include a leak check, so a change that adds a path from someone's computer, a real email address, a phone number or a key cannot be merged.
- **Every month** it opens an issue if a hand-kept registry list has gone stale.
- **Every week** it checks whether the parts its jobs are built from have newer versions.

## Tests

```
python -m unittest
```

They use made-up people and brokers. Nothing is sent and nothing is downloaded.

## License

MIT. Take it, change it, share it. The broker list is a public record published by the State of California and is not covered by this license.

From data brokers with love.

## Policy

**By using this tool you accept the [policy](policy.md). Please read it.** In short:

- It is free, open source, and comes with no warranty or promise of any kind.
- It is not legal advice.
- You send the letters, in your own name, from your own mailbox. You alone are responsible for them.
- The people who make this tool never see your details, your letters, your passwords or the replies you get.
- The people who make this tool are not responsible for how anyone uses it.

The policy covers every version since the first release on 26 November 2026, and every version after it.
