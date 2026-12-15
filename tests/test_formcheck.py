"""Reading a broker's web form before you fill it in, from local pages only."""

import http.client
import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

from fuck_data_brokers import addresses, errors, formcheck, pages, person, replies

from .support import FdbCase


ONETRUST_FORM = '<html><script id="dsar-components-state" type="application/json">' + json.dumps({
    'G.json./assets/configs/environment.json?': {'body': {'production': True}},
    'G.json.http://datasubject-access:8080/datasubject/v2/webform/abc/publish?': {'body': {
        'requestTypes': [{'fieldName': 'RequestType1', 'isSelected': True}, {'fieldName': 'RequestType2', 'isSelected': True}],
        'formTranslations': {'en-us': {'RequestType1': 'Delete my information', 'RequestType2': 'Access my information', 'firstName': 'First Name', 'email': 'Email',
                                       'phoneNumber': 'Phone Number', 'address': 'Street Address', 'dateOfBirth': 'Date of Birth', 'nationalId': 'Social Security Number (last 4)',
                                       'country': 'Country', 'loyaltyId': 'Loyalty ID', 'formField9': 'Is there a minor in the household?', 'zip': 'Zip'}},
        'formFields': [
            {'fieldKey': 'requestTypes', 'inputType': 'Multiselect', 'isSelected': True, 'isRequired': True},
            {'fieldKey': 'firstName', 'inputType': 'Text Field', 'isSelected': True, 'isRequired': True},
            {'fieldKey': 'email', 'inputType': 'Email', 'isSelected': True, 'isRequired': True},
            {'fieldKey': 'phoneNumber', 'inputType': 'Phone', 'isSelected': True, 'isRequired': True},
            {'fieldKey': 'address', 'inputType': 'Text Field', 'isSelected': True, 'isRequired': False},
            {'fieldKey': 'country', 'inputType': 'Select', 'isSelected': True, 'isRequired': True},
            {'fieldKey': 'zip', 'inputType': 'Text Field', 'isSelected': False, 'isRequired': True},
            {'fieldKey': 'loyaltyId', 'inputType': 'Text Field', 'isSelected': True, 'isHidden': True, 'isRequired': True},
            {'fieldKey': 'moreDetailsHelpText', 'inputType': 'TextBlock', 'isSelected': True},
            # shown only for an access request: never on a deletion
            {'fieldKey': 'dateOfBirth', 'inputType': 'DateTime', 'isSelected': True, 'isRequired': True, 'hasVisibilityRule': True, 'visibilityRules': {'rules': [
                {'ruleConditions': [{'selectedField': 'requestTypes', 'ruleSubConditions': [{'comparisonOperator': 'EQUALS', 'valueToCompareWith': 'RequestType2'}]}], 'actions': [{'action': 'SHOW_QUESTION'}]}]}},
            # shown for a deletion: asked
            {'fieldKey': 'nationalId', 'inputType': 'Text Field', 'isSelected': True, 'isRequired': True, 'hasVisibilityRule': True, 'visibilityRules': {'rules': [
                {'ruleConditions': [{'selectedField': 'requestTypes', 'ruleSubConditions': [{'comparisonOperator': 'EQUALS', 'valueToCompareWith': 'RequestType1'}]}], 'actions': [{'action': 'SHOW_QUESTION'}]}]}},
            # a rule on some other answer: only sometimes
            {'fieldKey': 'formField9', 'inputType': 'Text Field', 'isSelected': True, 'isRequired': True, 'hasVisibilityRule': True},
        ],
        'formSettingInputs': [{'fieldName': 'AttachmentSubmission', 'value': True}],
        'idVerification': {'EmailVerification': True, 'EnablePhoneNumberVerification': True, 'IdVerificationEnabled': False}}}}).replace('"', '&q;') + '</script></html>'


GOOGLE_FORM = '<script>var FB_PUBLIC_LOAD_DATA_ = ' + json.dumps([None, ['about', [
    [1, 'Where do you live?', None, 2, [[11, [['US'], ['Outside the US']], 1]]],
    [2, 'Email Address', None, 0, [[12, None, 1]]],
    [3, 'US residents', None, 8, None],
    [4, 'Street Address', None, 0, [[14, None, 1]]],
    [5, 'Telephone', None, 0, [[15, None, 0]]],
]]]) + ';</script>'


PLAIN_FORM = '''<form action="/x" method="post"><input type="hidden" name="token" value="1">
<label for="n">Full name <span class="gfield_required">*</span></label><input id="n" name="name">
<label for="e">Email</label><input id="e" name="email" required>
<label for="b">Birthdate</label><input id="b" name="dob" aria-required="true">
<label>Phone <input name="phone"></label>
<label for="p">Proof of authorization (agents) *</label><input id="p" type="file" name="proof">
<input type="submit" value="Send"></form>'''

# A label that sits before its box, field names hidden in base64, a hidden list of required fields,
# decoy boxes for robots, and the site's own search form above it all.
FORMMAIL_FORM = '''<nav><label class="toggle"><a href="/lists">Mailing Lists</a></label></nav><form action="search.php"><input type="text" name="search"></form>
<form method="post" action="backend/send.php">
<div><input class="form_field_main" type="text" name="ERA"><input class="form_field_main" type="text" name="FIP"></div>
<label>First Name: <req>*</req></label><input type="text" name="Rmlyc3ROYW1l">
<label>Birth Year: <req>*</req></label><input type="text" name="QmlydGhZZWFy">
<label>Address: <req>*</req></label><input type="text" name="QWRkcmVzczE=">
<label>Zip Code: </label><input type="text" name="Wmlw">
<label>Email Address:</label><input type="text" name="RW1haWw=">
<label>Phone Number:</label><input type="text" name="UGhvbmVOdW1iZXI=">
<input type="hidden" name="required" value="FirstName,Address1,Zip,Email"></form>'''


class FormCheckTests(FdbCase):
    def form_broker(self):
        self.person()
        return next(iter(self.state['brokers'].values()))  # Example Broker 1: broker1.example.com

    def test_a_onetrust_form_says_what_a_deletion_request_must_give_and_what_it_need_not(self):
        found = formcheck.check_form('https://privacyportal.onetrust.com/webform/a/b', self.form_broker(), read=lambda url, broker: ONETRUST_FORM)
        self.assertEqual(found['made_with'], 'OneTrust')
        labels = [f['label'] for f in found['fields']]
        self.assertNotIn('Date of Birth', labels, 'shown only for access requests')
        self.assertNotIn('Zip', labels, 'not on the form')
        self.assertNotIn('Loyalty ID', labels, 'hidden')
        self.assertEqual(found['needs'], ['identity document', 'phone number'])
        self.assertEqual(found['optional'], ['file upload', 'street address'])
        self.assertTrue(found['email_check'] and found['phone_check'])
        self.assertIn('It insists on: identity document, phone number.', found['meaning'])
        self.assertIn('run "noid"', found['meaning'])
        self.assertEqual(next(f['required'] for f in found['fields'] if f['label'].startswith('Is there a minor')), 'sometimes')

    def test_a_google_form_counts_later_sections_as_sometimes(self):
        found = formcheck.check_form('https://docs.google.com/forms/d/e/x/viewform', self.form_broker(), read=lambda url, broker: GOOGLE_FORM)
        self.assertEqual(found['made_with'], 'Google Forms')
        self.assertEqual((found['needs'], found['may_need'], found['optional']), ([], ['street address'], ['phone number']))
        self.assertIn('It needs nothing your letter did not already give them.', found['meaning'])
        for label, asks in [('State', 'region'), ('In which state do you reside?', 'region'), ('Please state what information you would like deleted', ''), ('Please state the Personal Information you would like corrected', '')]:
            self.assertEqual(formcheck.asks_for(label), asks, label)

    def test_a_plain_form_reads_labels_and_required_marks_and_an_agent_upload_is_not_asked_of_you(self):
        found = formcheck.check_form('https://broker1.example.com/privacy', self.form_broker(), read=lambda url, broker: PLAIN_FORM)
        fields = {f['label']: f['required'] for f in found['fields']}
        self.assertEqual(fields, {'Full name': 'yes', 'Email': 'yes', 'Birthdate': 'yes', 'Phone': 'no', 'Proof of authorization (agents)': 'sometimes'})
        self.assertEqual((found['needs'], found['may_need'], found['optional']), (['date of birth'], ['file upload'], ['phone number']))

    def test_a_label_before_its_box_and_a_hidden_list_of_required_fields_are_read(self):
        found = formcheck.check_form('https://broker1.example.com/privacy', self.form_broker(), read=lambda url, broker: FORMMAIL_FORM)
        fields = {f['label']: f['required'] for f in found['fields']}
        self.assertEqual(fields, {'First Name:': 'yes', 'Birth Year:': 'yes', 'Address:': 'yes', 'Zip Code:': 'yes', 'Email Address:': 'yes', 'Phone Number:': 'no'})
        self.assertEqual((found['needs'], found['optional']), (['date of birth', 'postal code', 'street address'], ['phone number']))
        # A box with no label that must be filled is a question, not a trap; a research company's form is not a site search.
        for page in ('<form method="post"><label for="e">Email *</label><input id="e" name="email" required><p>Date of birth</p><input name="dob" required></form>',
                     '<form action="/research/opt-out" method="post"><label for="e">Email *</label><input id="e" name="email" required>'
                     '<label for="d">Date of birth *</label><input id="d" name="dob" required></form>'):
            self.assertEqual(formcheck.check_form('https://broker1.example.com/privacy', self.form_broker(), read=lambda url, broker: page)['needs'], ['date of birth'], page)

    def test_a_box_whose_class_says_required_is_required(self):
        # Canada Pages' removal form: jQuery Validate marks every box with class="required", and checks it in the browser.
        page = ('''<form action="https://example.com/directory/search.php" class="custom_search"><input placeholder="What do you want to find?" name="txtwhat"></form>'''
                '''<form action="/remove-info-submit.php" method="post" onSubmit="return validate_form_info(this)">'''
                '''<label> Full Name: <input name="name" class="form-control required" type="text"></label>'''
                '''<label> Address: <input name="address" class="form-control required" type="text"></label>'''
                '''<label> Phone: <input name="phone" class="form-control required number" type="text"></label>'''
                '''<label> Fax: <input name="fax" class="form-control not-required" type="text"></label>'''
                '''<label> Email Address: <input name="email" class="form-control required email" type="text"></label></form>''')
        found = formcheck.check_form('https://broker1.example.com/privacy', self.form_broker(), read=lambda url, broker: page)
        self.assertEqual({f['label']: f['required'] for f in found['fields']}, {'Full Name:': 'yes', 'Address:': 'yes', 'Phone:': 'yes', 'Fax:': 'no', 'Email Address:': 'yes'})
        self.assertEqual(found['needs'], ['phone number', 'street address'])

    def test_a_page_built_by_scripts_is_called_unknown_not_guessed(self):
        found = formcheck.check_form('https://broker1.example.com/privacy', self.form_broker(), read=lambda url, broker: '<div id="root"></div><script src="app.js"></script>')
        self.assertEqual((found['made_with'], found['fields']), ('unknown', []))
        self.assertIn('Open it and look', found['meaning'])
        for search in ('<form action="/search"><input name="q" aria-label="Search"></form>', '<form><label for="s">What can we help you find?</label><input id="s" name="s"><select name="where"></select></form>'):
            self.assertEqual(formcheck.check_form('https://broker1.example.com/privacy', self.form_broker(), read=lambda url, broker: search)['made_with'], 'unknown', search)

    def test_only_their_own_site_or_a_form_service_is_ever_read(self):
        broker = self.form_broker()
        for url, ok in [('https://broker1.example.com/privacy', True), ('https://www.broker1.example.com/x', True), ('https://privacyportal.onetrust.com/webform/a/b', True),
                        ('https://acme-privacy.my.onetrust.com/webform/a/b', True), ('https://docs.google.com/forms/d/e/x/viewform', False), ('https://docs.google.com/document/d/x', False),
                        ('http://broker1.example.com/privacy', False), ('https://tracker.example.net/click?u=1', False), ('https://evil-onetrust.com/x', False)]:
            self.assertEqual(formcheck.form_host_allowed(url, broker), ok, url)
        with mock.patch.object(urllib.request.OpenerDirector, 'open') as opened:
            with self.assertRaises(errors.Oops):
                formcheck.read_page('https://tracker.example.net/click', broker)
            opened.assert_not_called()
            opened.return_value.__enter__.return_value.read.return_value = b'<form></form>'
            formcheck.read_page('https://broker1.example.com/privacy', broker)
            sent = opened.call_args[0][0]
            self.assertNotIn('Cookie', sent.headers)
            self.assertIn('fuck_data_brokers', sent.headers['User-agent'])

    def test_every_hop_of_a_redirect_is_checked_before_it_is_asked_for(self):
        hop, asked = formcheck.StayOnTheirSite(self.form_broker()), urllib.request.Request('https://broker1.example.com/privacy')
        self.assertEqual(hop.redirect_request(asked, None, 302, 'Found', {}, 'https://privacyportal.onetrust.com/webform/a/b').full_url, 'https://privacyportal.onetrust.com/webform/a/b')
        for elsewhere in ('http://broker1.example.com/privacy', 'https://tracker.example.net/x', 'ftp://broker1.example.com/f'):
            with self.assertRaises(errors.Oops, msg=elsewhere):
                hop.redirect_request(asked, None, 302, 'Found', {}, elsewhere)

    def test_a_google_form_is_theirs_only_when_their_record_names_it_or_their_own_site_sends_you_there(self):
        """Anyone can make a Google Form, so a link to one proves nothing about whose it is. It counts as the broker's
        only when it is the very form their record names, or their own site redirects to it. A reply that names
        another is still read and the request still goes to their form: their own page, with the link set aside and
        named, so the person can look at it themselves."""
        theirs, stranger = ('https://docs.google.com/forms/d/e/1FAIpQLSeTheirOwnForm0123456789/viewform', 'https://docs.google.com/forms/d/e/1FAIpQLSeSomeoneElses0123456789/viewform')
        broker = self.form_broker()
        broker['rights_url'], broker['website'] = theirs, theirs  # as one registry has it: no site but the form
        for url, ok in [(theirs, True), (theirs.replace('/viewform', '/viewform?usp=sf_link'), True), (stranger, False), ('https://docs.google.com/document/d/x', False),
                        ('https://www.google.com/', False), ('https://docs.google.com/forms/u/0/', False)]:
            self.assertEqual(formcheck.form_host_allowed(url, broker), ok, url)
        broker['rights_url'], broker['website'] = '', 'https://broker1.example.com'
        hop = formcheck.StayOnTheirSite(broker)
        self.assertEqual(hop.redirect_request(urllib.request.Request('https://broker1.example.com/privacy'), None, 302, 'Found', {}, stranger).full_url, stranger,
                         'their own site sending you there vouches for it')
        for start in ('https://privacyportal.onetrust.com/webform/a/b', theirs):
            with self.assertRaises(errors.Oops, msg=start):
                hop.redirect_request(urllib.request.Request(start), None, 302, 'Found', {}, stranger)

        request = self.sent_request()
        broker = self.state['brokers'][request['broker']]
        result = replies.read_reply(self.state, request['ref'], 'This mailbox is not monitored. Please fill in our deletion form: ' + stranger)
        self.assertEqual((result['kind'], request['state']), ('use_form', 'form'), 'the reply is still read and the request still goes to their form')
        self.assertNotIn('form_url', request)
        self.assertEqual(formcheck.request_form(self.state, request), addresses.form_url(broker), 'their own page, not the stranger\'s form')
        self.assertIn(stranger, result['meaning'], 'the link set aside is named')
        with mock.patch.object(urllib.request.OpenerDirector, 'open') as opened:
            opened.return_value.__enter__.return_value.read.return_value = GOOGLE_FORM.encode()
            found = formcheck.form_check(self.state, request['ref'], stranger)
        self.assertEqual(opened.call_args[0][0].full_url, stranger, 'a form the person gives themselves is read for them')
        self.assertIn('anyone can make one', found['meaning'])
        self.assertNotIn('form_url', request, 'and reading it does not make it theirs')
        broker['rights_url'] = theirs
        replies.read_reply(self.state, request['ref'], 'Please fill in our deletion form: ' + theirs)
        self.assertEqual(request.get('form_url'), theirs, 'the form their record names is kept')

    def test_a_label_around_its_box_names_that_box_and_an_odd_page_is_unknown_not_a_crash(self):
        broker = self.form_broker()
        page = '<form><label>Date of birth <input name="f3" required></label><label>Your name <input name="f1" required></label></form>'
        self.assertEqual([(f['label'], f['required']) for f in formcheck.html_form_fields(page)['fields']], [('Date of birth', 'yes'), ('Your name', 'yes')])
        state = '<script id="dsar-components-state" type="application/json">'
        for odd in (state + '{"a/webform/b": {"body": {"requestTypes": [{"isSelected": true}]}}}</script>', state + '{"a/webform/b": {"body": {"formTranslations": null}}}</script>',
                    state + '{nope</script>', '<script>var FB_PUBLIC_LOAD_DATA_ = [null];</script>'):
            self.assertEqual(formcheck.check_form('https://broker1.example.com/privacy', broker, read=lambda url, b: odd)['made_with'], 'unknown', odd)
        for label, asks in [('Year of birth', 'date of birth'), ('Postal address', 'street address'), ('Postal code', 'postal code')]:
            self.assertEqual(formcheck.asks_for(label), asks, label)

    def test_a_form_link_never_turns_the_settled_answer_into_a_form_for_a_broker_with_no_form_page(self):
        request = self.sent_request()
        broker = self.state['brokers'][request['broker']]
        broker.pop('website', None), broker.pop('rights_url', None)
        result = replies.read_reply(self.state, request['ref'], 'Please submit your deletion request through our privacy portal: https://privacyportal.onetrust.com/webform/t/delete')
        self.assertEqual((result['kind'], request['state'], result['answer']['kind']), ('use_form', 'answered', 'use_form'))

    def test_a_link_carrying_your_plus_from_address_is_never_kept(self):
        """Review R11.4: a broker can make the link from the address the letter came from (you+privacy@), not only
        from the one it was asked to reply to."""
        request = self.sent_request()
        broker = self.state['brokers'][request['broker']]
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california', plus_tag='privacy')
        sender = person.for_broker(self.state['profile'], broker)['sender']
        replies.read_reply(self.state, request['ref'], 'Please submit your deletion request through our privacy portal: https://broker1.example.com/request?email=' + urllib.parse.quote(sender))
        self.assertEqual(request['state'], 'form')
        self.assertNotIn('request?email=', request.get('form_url', ''), 'opening it would tell them their mail was read')

    def test_a_link_carrying_your_mailbox_in_any_plus_form_is_never_kept(self):
        """Review R12.1: a letter went from an earlier plus word, or Microsoft sent it from the bare mailbox while the
        profile keeps that mailbox for replies only. A link built from either address is yours alone too."""
        broker = self.form_broker()
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california',
                           email2='avery.known@example.org', reply_only=True, plus_tag='newword')
        mine = person.for_broker(self.state['profile'], broker)
        for address in ('avery+privacy@example.com', 'avery@example.com', 'Avery+Old.Word@Example.com'):
            with self.subTest(address):
                link = 'https://broker1.example.com/request?email=' + urllib.parse.quote(address)
                self.assertEqual(formcheck.form_link('Please use our privacy portal: ' + link, broker, mine), '')
        # Review R13.1: a sign-in link whose return link carries the address, so the address is encoded twice.
        inner = 'https://broker1.example.com/form?email=' + urllib.parse.quote('avery+privacy@example.com')
        nested = 'https://broker1.example.com/login?returnTo=' + urllib.parse.quote(inner, safe='')
        self.assertEqual(formcheck.form_link('Please use our privacy portal: ' + nested, broker, mine), '')
        nested_ref = 'https://broker1.example.com/login?returnTo=' + urllib.parse.quote(urllib.parse.quote('/form/req-1a2b3c4d', safe=''), safe='')
        self.assertEqual(formcheck.form_link('Please use our privacy portal: ' + nested_ref, broker, mine, 'req-1a2b3c4d'), '')
        # Review R14.1: an address with "%" in it changes at the next decode, so every level is checked.
        odd = dict(mine, email2='avery%2Fwork@example.net')
        link = 'https://broker1.example.com/request?email=' + urllib.parse.quote('avery%2Fwork@example.net')
        self.assertEqual(formcheck.form_link('Please use our privacy portal: ' + link, broker, odd), '')
        # Review R15: Gmail ignores dots (a link with the dotless address is yours), and two query values are never one address.
        gmail = dict(mine, email='a.very+word@gmail.com', email2='', sender='', mailbox='a.very@gmail.com')
        self.assertEqual(formcheck.form_link('Please use our privacy portal: https://broker1.example.com/request?e=avery%40gmail.com', broker, gmail), '')
        # Review R16.1: an apostrophe is part of an address (o'connor@), as the upstream check knew.
        irish = dict(mine, email2="avery.o'connor@example.com")
        for address in ("avery.o'connor@example.com", "avery.o'connor+x@example.com"):
            link = 'https://broker1.example.com/request?email=' + urllib.parse.quote(address)
            self.assertEqual(formcheck.form_link('Please use our privacy portal: ' + link, broker, irish), '', address)
        # Review R17.2: encodeURIComponent leaves the apostrophe as it is, and the link must not be cut there.
        for address in ("avery.o'connor@example.com", "avery.o'connor+privacy@example.com"):
            link = 'https://broker1.example.com/request?email=' + urllib.parse.quote(address, safe="'")
            self.assertEqual(formcheck.form_link('Please use our privacy portal: ' + link, broker, irish), '', address)
        # Review R18.1: the link kept ends at the quote that opened it; the address check still reads past that quote.
        for quoted in ("'https://broker1.example.com/request'.", "'https://broker1.example.com/request'[1]."):
            self.assertEqual(formcheck.form_link('Please use our privacy portal: ' + quoted, broker, irish), 'https://broker1.example.com/request', quoted)
        inside = "'https://broker1.example.com/request?email=" + urllib.parse.quote("avery.o'connor@example.com", safe="'") + "'"
        self.assertEqual(formcheck.form_link('Please use our privacy portal: ' + inside, broker, irish), '', 'a quoted link with your address')
        public = 'https://broker1.example.com/request?source=avery+portal&help=helpdesk%40gmail.com'
        self.assertEqual(formcheck.form_link('Please use our privacy portal: ' + public, broker, gmail), public)
        self.assertEqual(formcheck.form_link('Please use our privacy portal: https://broker1.example.com/request', broker, mine), 'https://broker1.example.com/request')
        self.assertEqual(formcheck.form_link('Please use our privacy portal: https://broker1.example.com/r?e=zavery%40example.net', broker, mine),
                         'https://broker1.example.com/r?e=zavery%40example.net', 'another domain is not yours')

    def test_a_link_carrying_your_per_broker_address_is_never_kept(self):
        request = self.sent_request()
        broker = self.state['brokers'][request['broker']]
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california', alias_domain='optout.example.net')
        alias = person.for_broker(self.state['profile'], broker)['email']
        replies.read_reply(self.state, request['ref'], 'Please submit your deletion request through our privacy portal: https://broker1.example.com/request?email=' + urllib.parse.quote(alias))
        self.assertEqual(request['state'], 'form')
        self.assertNotIn('request?email=', request.get('form_url', ''), 'opening it would tell them their mail was read')

    def test_the_form_a_reply_names_is_kept_but_never_a_link_made_for_you(self):
        broker, profile = self.form_broker(), self.state['profile']
        reply = ('To opt out of sales click here https://privacyportal.onetrust.com/webform/t/optout.\n'
                 'For a data deletion request, please click here <https://privacyportal.onetrust.com/webform/t/delete>.\n'
                 'Track: https://abc.r.us-east-1.awstrack.me/I0/x and yours: https://broker1.example.com/r?e=avery%40example.com')
        self.assertEqual(formcheck.form_link(reply, broker, profile), 'https://privacyportal.onetrust.com/webform/t/delete')
        self.assertEqual(formcheck.form_link('Confirm: https://broker1.example.com/confirm/avery@example.com', broker, profile), '')
        self.assertEqual(formcheck.form_link('See https://broker1.example.com/req-1a2b3c4d/form', broker, profile, 'req-1a2b3c4d'), '')

    def test_a_use_our_form_reply_keeps_its_link_and_checkform_reads_it(self):
        request = self.sent_request()
        result = replies.read_reply(self.state, request['ref'], 'This mailbox is not monitored. Please submit your deletion request through our privacy portal: https://privacyportal.onetrust.com/webform/t/delete')
        self.assertEqual(result['form'], 'https://privacyportal.onetrust.com/webform/t/delete')
        self.assertEqual(formcheck.request_form(self.state, request), 'https://privacyportal.onetrust.com/webform/t/delete')
        with mock.patch.object(formcheck, 'read_page', return_value=ONETRUST_FORM) as read:
            found = formcheck.form_check(self.state, request['ref'])
        self.assertEqual(read.call_args[0][0], 'https://privacyportal.onetrust.com/webform/t/delete')
        self.assertEqual(found['needs'], ['identity document', 'phone number'])
        self.assertEqual(request['form_check']['needs'], ['identity document', 'phone number'])
        page = Path(pages.write_forms_page(self.state)).read_text(encoding='utf-8')
        self.assertIn('href="https://privacyportal.onetrust.com/webform/t/delete"', page)
        self.assertIn('What it asks:', page)
        with self.assertRaises(errors.Oops):
            formcheck.form_check(self.state, 'req-00000000')
        with mock.patch.object(formcheck, 'read_page', side_effect=urllib.error.URLError('timed out')):
            with self.assertRaises(errors.Oops):
                formcheck.form_check(self.state, request['ref'])
        with mock.patch.object(formcheck, 'read_page', side_effect=http.client.IncompleteRead(b'part')):
            with self.assertRaises(errors.Oops):
                formcheck.form_check(self.state, request['ref'])
        lower = formcheck.html_form_fields('<form><label for="d">Date of birth (required)</label><input id="d" name="dob"></form>')
        self.assertEqual(lower['fields'][0]['label'], 'Date of birth')
        self.assertEqual(lower['fields'][0]['required'], 'yes')
