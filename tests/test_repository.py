"""The repository itself: nothing personal or secret is ever committed."""

import os
import re
import subprocess
from pathlib import Path

from .support import FdbCase


class RepositoryTests(FdbCase):
    def repository_files(self):
        root = Path(__file__).resolve().parent.parent  # the repository folder
        try:
            listed = subprocess.run(['git', 'ls-files'], cwd=root, capture_output=True, text=True, timeout=30)
            names = [name for name in listed.stdout.splitlines() if name] if listed.returncode == 0 else []
        except (OSError, subprocess.SubprocessError):
            names = []
        if not names:  # not a git checkout: look at everything that is not obviously local
            names = [str(p.relative_to(root)).replace(os.sep, '/') for p in root.rglob('*') if p.is_file() and '.git/' not in str(p).replace(os.sep, '/') + '/' and '__pycache__' not in p.parts]
        return root, names

    def test_nothing_personal_or_secret_is_in_the_repository(self):
        """Runs on every push. It knows nobody's name: it looks for the shapes that leaks take."""
        root, names = self.repository_files()
        self.assertIn('fuck_data_brokers.py', names)
        local_only = [name for name in names if name.split('/')[0] in ('outbox', '.fuck_data_brokers') or name.endswith(('state.json', '.eml', 'send.html', 'forms.html', 'update.txt', 'message.txt'))]
        self.assertEqual(local_only, [], 'files that hold a real person\'s details are never committed')
        shapes = {
            'a path on someone\'s computer': r'[A-Za-z]:\\{1,2}Users\\{1,2}[^\\\s<]|/(?:home|Users)/(?!runner/)[a-z][a-z0-9_.-]+/|\bOneDrive\b|\bAppData\b',
            'a private network address': r'\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b',
            'a key or token': r'gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|sk-[A-Za-z0-9_-]{24,}|AKIA[0-9A-Z]{16}|xox[abpr]-[A-Za-z0-9-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----',
            'a saved password': r'(?i)\b(?:FDB_SMTP_PASS|password|passwd|secret|api[_-]?key)\b\s*[:=]\s*["\'][^"\'\s]{8,}["\']',
        }
        allowed_mail = re.compile(r'@(?:[a-z0-9-]+\.)*example(?:\.(?:com|org|net))?$|@users\.noreply\.github\.com$')
        known_mail = {'cai.communications@cai.gouv.qc.ca', 'oaicintake@oaic.gov.au', 'ppa@justice.gov.il', 'contactenos@sic.gov.co','someone@gmail.com', 'avery@gmail.com', 'avery@hotmail.com',
                      'a.very@gmail.com', 'a.very+x@gmail.com', 'a.very+word@gmail.com', 'a.very+old@googlemail.com', 'a.very.exampleton@gmail.com'}  # made-up Gmail dot forms
        found = []
        for name in names:
            if name.endswith(('.png', '.jpg', '.ico', '.gif')):
                continue
            text = (root / name).read_text(encoding='utf-8', errors='replace')
            if name.startswith('tests/'):  # the tests use an obvious fake password, and this test holds the shapes themselves
                text = text.split('    def test_nothing_personal_or_secret_is_in_the_repository')[0].replace('app-password-for-test', '')
            for what, shape in shapes.items():
                for hit in re.finditer(shape, text):
                    found.append(name + ': ' + what + ': ' + hit.group(0)[:40])
            if name in ('src/fuck_data_brokers/data/' + list_name for list_name in ('brokers.json', 'more_brokers.json', 'platforms.json')):
                continue  # the companies' own published privacy contacts
            for address in set(re.findall(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', text)):
                if not allowed_mail.search(address.lower()) and address.lower() not in known_mail:
                    found.append(name + ': an email address that is not a made-up one: ' + address)
            for phone in re.findall(r'\(\d{3}\)\s?\d{3}[-. ]\d{4}|\b\d{3}[-.]\d{3}[-.]\d{4}\b', text):
                found.append(name + ': a phone number: ' + phone)
        self.assertEqual(found, [])

    def test_the_leak_check_would_catch_a_leak(self):
        shapes = [r'[A-Za-z]:\\{1,2}Users\\{1,2}[^\\\s<]', r'[A-Za-z]:\\{1,2}Users\\{1,2}[^\\\s<]', r'/(?:home|Users)/(?!runner/)[a-z][a-z0-9_.-]+/', r'gh[pousr]_[A-Za-z0-9]{30,}', r'\(\d{3}\)\s?\d{3}[-. ]\d{4}']
        leaks = ['C:' + '\\' + 'Users' + '\\' + 'someone' + '\\' + 'file.txt', 'C:' + '\\\\' + 'Users' + '\\\\' + 'someone' + '\\\\' + 'file.txt', '/' + 'home' + '/someone/file', 'gh' + 'p_' + 'a' * 36, '(555) ' + '123-4567']
        for shape, leak in zip(shapes, leaks):
            self.assertRegex(leak, shape)
        for placeholder in ('C:' + '\\' + 'Users' + '\\' + '<you>', 'C:' + '\\\\' + 'Users' + '\\\\' + '<you>'):
            self.assertNotRegex(placeholder, shapes[0])
