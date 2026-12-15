"""You: the details a letter carries, and free official steps for where you live."""

import re

from . import errors, laws


def set_profile(state, name, email, city, region, country, place, email2='', reply_only=False, alias_domain='', other_names='', plus_tag=''):
    """other_names: other names brokers may file you under (a name without accents, a former name), separated by commas.
    reply_only: `email` is a mailbox made only for these requests, so no broker can hold it. Letters then give
    brokers only the addresses in `email2` to find you by, and ask them not to add the new address to your records.
    alias_domain: your own catch-all domain; each broker is then written from an address of its own there.
    plus_tag: a word for plus addressing on your own address (you+word@example.com): letters go from that address, and
    each broker is asked to reply to an address of its own (you+broker@example.com), so its replies name it."""
    name = ' '.join(name.split()) if isinstance(name, str) else ''
    email, reply_only, alias_domain = str(email).strip(), reply_only is True, str(alias_domain or '').strip().lower().lstrip('@')
    others = [address.strip() for address in str(email2 or '').split(',') if address.strip()]  # brokers may hold several
    email2 = ', '.join(others)
    names = [' '.join(n.split()) for n in str(other_names or '').split(',') if n.strip()]
    # Once each, ignoring case only: lower(), not casefold(), so Weiß and Weiss stay two spellings a broker may file you under.
    names = [n for i, n in enumerate(names) if n.lower() not in [m.lower() for m in names[:i]]]
    other_names, plus_tag = ', '.join(names), str(plus_tag or '').strip().lower().lstrip('+')
    checks = [(any(c.isalpha() for c in name), 'Enter your full legal name as you use it.'), (all(re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', address) for address in [email] + others), 'That does not look like an email address.'),
              (email.lower() not in (address.lower() for address in others), 'The other email has to be different from the first one.'),
              (all(any(c.isalpha() for c in n) for n in names), 'Each other name needs letters, such as a name without accents or a former name.'),
              (name.lower() not in (n.lower() for n in names), 'An other name has to be different from your full legal name.'), (place in laws.PLACES, 'Where you live must be one of: ' + ', '.join(laws.PLACES)),
              (email2 or not reply_only, 'An address used only for privacy requests needs the address brokers know as the other email, so they can find you.'),
              (not alias_domain or re.fullmatch(r'([a-z0-9-]+\.)+[a-z]{2,}', alias_domain), 'That does not look like a domain, such as optout.example.com.'),
              (not plus_tag or re.fullmatch(r'[a-z0-9][a-z0-9-]{0,29}', plus_tag), 'The plus word takes only letters, digits and dashes, such as privacy.'),
              (not plus_tag or '+' not in email.split('@')[0], 'Give your address without a plus part; the tool adds one for each broker.'),
              (not plus_tag or len(email.split('@')[0].encode('utf-8')) + 1 + len(plus_tag) <= 64, 'Your address with the plus word is longer than mail servers take; use a shorter word.'),
              (not (plus_tag and alias_domain), 'Use either your own catch-all domain or a plus word, not both.'),
              (not (plus_tag and state.get('simplelogin')), 'SimpleLogin sends your letters; turn it off (setup --simplelogin off) before you set a plus word.'),
              # A new plus word that is a broker's own word would ask that broker to reply to the From address. Checked only
              # when the word changes, so a broker added to the list later never stops you from saving your other details.
              (not plus_tag or plus_tag == (state.get('profile') or {}).get('plus_tag') or plus_tag not in {broker_tag({'email': email}, b) for b in state.get('brokers', {}).values()},
               'The plus word is also the name of a broker on your list; use another word, such as privacy.')]
    if not all(fine for fine, _ in checks):
        raise errors.Oops(next(why for fine, why in checks if not fine))
    state['profile'] = {'name': name, **({'other_names': other_names} if other_names else {}), 'email': email, **({'email2': email2} if email2 else {}), **({'alias_domain': alias_domain} if alias_domain else {}), **({'plus_tag': plus_tag} if plus_tag else {}), 'city': ' '.join(str(city).split()), 'region': ' '.join(str(region).split()), 'country': ' '.join(str(country).split()), 'place': place, **({'reply_only': True} if reply_only else {})}
    return state['profile']


def other_names(profile):
    """The other names a broker may hold you under, in the order you gave them."""
    return [n.strip() for n in str(profile.get('other_names') or '').split(',') if n.strip()]


def own_emails(profile):
    return [address.strip() for address in [profile.get('email') or ''] + str(profile.get('email2') or '').split(',') if address.strip()]


LEGAL = {'inc', 'llc', 'ltd', 'pty', 'limited', 'co', 'corp', 'corporation', 'lp', 'llp', 'plc', 'gmbh', 'bv', 'sa', 'and', 'its', 'the', 'of', 'subsidiaries', 'affiliates', 'formerly'}


def broker_words(broker):
    """A broker's name as an address part: up to three words joined with "-", legal words left out."""
    words = [w for w in re.findall(r'[a-z0-9]+', str(broker.get('name', '')).lower().replace('.', '')) if w not in LEGAL]
    return '-'.join(words[:3])[:40].strip('-') or 'broker'


def broker_tag(profile, broker):
    """The plus word that names a broker in your address: its name words, cut so the local part stays within the
    64 octets SMTP allows (RFC 5321 4.5.3.1.1). Sending and matching both use it, so they always agree. It depends on
    the address and the broker's name only, so a letter that went out keeps naming its broker when the plus word changes."""
    room = 64 - len(profile['email'].rsplit('@', 1)[0].encode('utf-8')) - 1
    return broker_words(broker)[:room].strip('-') or 'broker'


GMAIL = {'gmail.com', 'googlemail.com'}


def mailbox_key(address):
    """The mailbox an address reaches, as one key: without its plus part, and for Gmail without dots, as Gmail delivers
    it (you+spokeo@example.com is you@example.com; a.very+x@gmail.com is avery@gmail.com). Every check of "is this your
    address" compares these keys, so a broker that writes the address another way still writes yours."""
    local, at, domain = str(address).strip().lower().rpartition('@')
    if not at:
        return str(address).strip().lower()
    local = local.split('+', 1)[0]
    return (local.replace('.', '') + '@gmail.com') if domain in GMAIL else local + '@' + domain


def plus_address(profile, word):
    local, domain = profile['email'].rsplit('@', 1)
    return local + '+' + word + '@' + domain


def for_broker(profile, broker):
    """With your own catch-all domain, each broker gets an address of its own, such as spokeo@optout.example.com, named after it: mail
    sold on from it names the broker that sold it. It is reply-only: the letter still finds you by the addresses brokers know.
    With a plus word, the letter goes from you+word@ (one "send mail as" address in your mail provider) and asks the
    broker to reply to you+spokeo@: the provider files that in your own mailbox, and the reply names the broker."""
    if profile.get('plus_tag'):
        return {**profile, 'email': plus_address(profile, broker_tag(profile, broker)), 'sender': plus_address(profile, profile['plus_tag']),
                'email2': ', '.join(lookup_emails(profile)), 'reply_only': True, 'mailbox': profile['email']}
    if not profile.get('alias_domain'):
        return profile
    return {**profile, 'email': broker_words(broker) + '@' + profile['alias_domain'], 'email2': ', '.join(lookup_emails(profile)), 'reply_only': True}


def sending(profile):
    """The From address of a letter, and the Reply-To address when replies go elsewhere ('' when they do not)."""
    sender = profile.get('sender') or profile['email']
    return sender, profile['email'] if sender != profile['email'] else ''


def lookup_emails(profile):
    """The addresses a broker is given to find you by. A mailbox made only for these requests is never one of them:
    no broker can hold it, and listing it would hand them a new address tied to your name."""
    return own_emails({'email2': profile['email2']}) if profile.get('reply_only') and profile.get('email2') else own_emails(profile)


def reply_only_note(profile):
    return (('Please reply to ' if sending(profile)[1] else 'I am writing from ') + profile['email'] + ', an address I use only for privacy requests. It is not in your records; '
            'please do not add it to them or link it to me, and use it only to reply to this request.') if profile.get('reply_only') else ''


DROP_TIP = ('You live in California, so use the state\'s own free service as well: DROP, at https://privacy.ca.gov/drop/ . One request there reaches every data broker '
            'registered in California, and they have to check it again at least every 45 days. It asks for your name, date of birth and ZIP code. '
            'This tool still covers brokers registered elsewhere, and it reads and answers what brokers write back.')


MORE = [(('california',), DROP_TIP),  # more than brokers: each step is free, and each line was read on the official page it links to
        (('california',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. California says covered businesses must honour it as your request not to sell or share your data. https://oag.ca.gov/privacy/ccpa/gpc'),
        (('new_jersey',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. Since 15 July 2025, a company that sells personal data or uses it for targeted advertising must let New Jersey consumers opt out through a user-selected universal opt-out mechanism (N.J.S.A. 56:8-166.11(b)(1), six months after the Act took effect on 15 January 2025). https://pub.njleg.gov/bills/2022/PL23/266_.HTM'),
        (('minnesota',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. Since 31 July 2025, a controller must let Minnesota consumers opt out of targeted advertising and the sale of their personal data through an opt-out preference signal (Minnesota Statutes, section 325M.14, subdivision 3). https://www.revisor.mn.gov/statutes/cite/325M.14'),
        (('new_hampshire',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. Since 1 January 2025, a controller must let New Hampshire consumers opt out of targeted advertising and the sale of their personal data through an opt-out preference signal (RSA 507-H:6, V(a)(1)(B)). https://gc.nh.gov/rsa/html/LII/507-H/507-H-6.htm'),
        (('oregon',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. Since 1 January 2026, a controller must let Oregon consumers send a signal that they opt out of the sale of their personal data or targeted advertising (ORS 646A.578(5)(c); Oregon Laws 2023, chapter 369, section 15(2)). https://www.oregonlegislature.gov/bills_laws/ors/ors646A.html'),
        (('delaware',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. Since 1 January 2026, a controller must let Delaware consumers opt out of targeted advertising and the sale of their personal data through an opt-out preference signal (6 Del. C. section 12D-106(e)(1)). https://delcode.delaware.gov/title6/c012d/index.html'),
        (('montana',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. Since 1 January 2025, a controller must let Montana consumers opt out of targeted advertising and the sale of their personal data through an opt-out preference signal (MCA 30-14-2809(3)(b)). https://mca.legmt.gov/bills/mca/title_0300/chapter_0140/part_0280/section_0090/0300-0140-0280-0090.html'),
        (('colorado',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. Since 1 July 2024, a controller that sells personal data or uses it for targeted advertising must let Colorado consumers opt out through a user-selected universal opt-out mechanism (C.R.S. 6-1-1306(1)(a)(IV)(B)). https://leg.colorado.gov/sites/default/files/images/olls/crs2024-title-06.pdf'),
        (('connecticut',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. Since 1 January 2025, a controller must let Connecticut consumers opt out of targeted advertising and the sale of their personal data through an opt-out preference signal (Conn. Gen. Stat. section 42-520, as amended by Public Act 25-113). https://www.cga.ct.gov/2026/sup/chap_743jj.htm'),
        (laws.US_PLACES, "Look up a broker by name or record number in Vermont's public registry. Check its listed opt-out methods before sending a request. https://bizfilings.vermont.gov/databrokersearch/Search"),
        (laws.US_PLACES, 'Stop sales calls: the National Do Not Call Registry is free and never expires. Register online, or by phone from the number you want listed. It does not stop scammers. https://consumer.ftc.gov/articles/national-do-not-call-registry-faqs'),
        (laws.US_PLACES, 'Freeze your credit: free at Equifax, Experian and TransUnion, each one separately. Nobody can open a new credit account in your name until you lift it. https://consumer.ftc.gov/articles/credit-freezes-and-fraud-alerts'),
        (laws.US_PLACES, 'Identity stolen? Report it to the FTC and get a free recovery plan with the letters already filled in. https://consumer.ftc.gov/articles/what-know-about-identity-theft'),
        (('quebec', 'canada_other'), 'Stop sales calls: the National Do Not Call List is free and your number stays on it permanently. Telemarketers get 31 days to comply; charities, political parties and pollsters are exempt. https://lnnte-dncl.gc.ca/en'),
        (('quebec', 'canada_other'), 'See what the credit bureaus hold on you: the report is free from both Equifax and TransUnion. https://www.canada.ca/en/financial-consumer-agency/services/credit-reports-score/order-credit-report.html'),
        (('uk',), 'Stop sales calls: register your landline or mobile with the Telephone Preference Service, free of charge. https://ico.org.uk/for-the-public/nuisance-calls/'),
        (('uk',), 'Stop addressed marketing mail: the Mailing Preference Service is free and takes up to three months to work fully. It does not cover mail to "The Occupier". https://www.mpsonline.org.uk/'),
        (('australia',), 'Stop telemarketing calls: register your personal phone, mobile or fax number on the Do Not Call Register. It is free, and telemarketers have 30 days to stop. Registered charities may still call, and it does not stop scams or SMS marketing. https://www.donotcall.gov.au/consumers/faqs-for-consumers/'),
        (('australia',), 'See what the credit reporting bodies hold on you: each must give you your credit report free once every 3 months. https://www.oaic.gov.au/privacy/your-privacy-rights/credit-reporting/access-your-credit-report'),
        (('australia',), 'Victim of fraud, or likely to be? Ask a credit reporting body to ban your credit report. The ban lasts 21 days and can be extended. https://www.oaic.gov.au/privacy/your-privacy-rights/credit-reporting/fraud-and-your-credit-report'),
        (('australia',), 'Identity stolen? IDCARE, the national identity and cyber support service, helps individuals free of charge. https://www.idcare.org/'),
        (('new_zealand',), 'Stop marketing calls and addressed marketing mail: the Marketing Association\'s Do Not Call and Do Not Mail lists are free for consumers. Not every company subscribes, they do not stop calls from overseas or mail from organisations you already deal with, and each person in a household registers separately. Credit providers that have a credit reporter pre-screen their marketing lists must leave out the names on the Do Not Mail list (Credit Reporting Privacy Code 2020, Schedule 10). https://marketing.org.nz/do-not-call-do-not-mail'),
        (('new_zealand',), 'See what the credit reporters hold on you: Centrix, Equifax and Experian (formerly illion) must each answer within 10 working days, and the report is free unless you ask for it within 3 working days, which may cost up to $10 (Credit Reporting Privacy Code 2020, rule 6 and clause 6). Links to all three: https://www.privacy.org.nz/privacy-principles/codes-of-practice/credit-reporting-privacy-code-2020/'),
        (('new_zealand',), 'Victim of fraud, or likely to be? Ask each credit reporter to suppress your credit report, free of charge. It lasts 10 working days at first, and you can ask for it to be extended for at least 12 months or indefinitely (Credit Reporting Privacy Code 2020, Schedule 8). https://www.privacy.org.nz/privacy-principles/codes-of-practice/credit-reporting-privacy-code-2020/credit-reporting-privacy-code-2020-in-force-1-may-2026/'),
        (('new_zealand',), 'Identity stolen, or scammed? IDCARE, the identity and cyber support service, takes calls from New Zealand on 0800 121 068. https://www.idcare.org/'),
        (('new_zealand',), 'Got a phishing email or text, or another online scam? Report it to the National Cyber Security Centre, online or by phone. https://www.ncsc.govt.nz/report/'),
        (('south_korea',), 'For a dispute over your personal information, you can apply to the Personal Information Dispute Mediation Committee online or in writing. The PIPC explains the process at https://pipc.go.kr/eng/user/lgp/ntp/dpm/introduction.do'),
        (('singapore',), 'Choose which telemarketing calls, texts and faxes to block for your Singapore number on the Do Not Call Registry. You can register for each separately at https://www.dnc.gov.sg/consumer/register'),
        (('hong_kong',), 'Hong Kong has separate do-not-call registers for commercial faxes, short messages and pre-recorded telephone messages. See https://www.ofca.gov.hk/en/consumer_focus/guide/others/uemo/dnc_public/public_info_dnc/index.html'),
        (('taiwan',), 'You can check your personal credit score in Chinese through the Joint Credit Information Center. The first score-only inquiry each calendar year is free. See https://www.jcic.org.tw/main_en/docDetail.aspx?docid=142&pid=393&uid=398'),
        (('india',), 'Choose which sales calls and messages can reach you: register your preference with TRAI\'s Customer Preference Registration Facility by SMS or a call to 1909, or through an app TRAI has approved. You can pick categories, times of day and days of the week. https://trai.gov.in/preference-registration'),
        (('india',), 'See what the credit bureaus hold on you: under the Reserve Bank of India\'s directions, each of the four credit information companies (CRIF, Equifax, Experian and TransUnion CIBIL) must give you one free full credit report, with your credit score, once a year (January to December), and show the link for it on its home page: https://rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12926'),
        (('turkey',), 'Planning to take a refusal to the Board? Under the Communiqué on applications to the data controller (Article 5), an email counts only if it comes from an address you gave the company before and it holds on file; otherwise send the request in writing, by registered email (KEP), or with a secure electronic or mobile signature. Article 5(2) also asks for your T.C. identity number (or, for a foreigner, nationality and passport number) and an address for notices, which this tool\'s letters leave out. https://www.resmigazete.gov.tr/eskiler/2018/03/20180310-6.htm'),
        (('eu',), 'Any organisation, not only a broker, has one month to answer a deletion request (two more for a complex one) and cannot charge for an ordinary one. No answer? Complain to your data protection authority: https://www.edpb.europa.eu/about-edpb/about-edpb/members_en')]


def more(state):
    return [text for places, text in MORE if need_profile(state)['place'] in places]


def need_profile(state):
    if not state.get('profile'):
        raise errors.Oops('Tell me who you are first: run "setup".')
    return state['profile']


def law_of(state):
    return laws.applicable(laws.PLACES[need_profile(state)['place']][1])
