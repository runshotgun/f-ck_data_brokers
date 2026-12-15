# This fork

A fork of [gary23w/f-ck_data_brokers](https://github.com/gary23w/f-ck_data_brokers) with a few fixes on top. It follows upstream: upstream's commits (most of them are broker list updates) are merged in, and the fixes stay as their own commits.

## The fixes

| Fix | What it changes |
|---|---|
| Threaded replies | A reply whose In-Reply-To or References names a letter's Message-ID is that letter's reply, from any domain (a broker can forward the letter to a contractor). The header pass reads those lines too, so a reply with a new subject is found. A thread that names the letters of two requests counts for neither, also when the mail repeats a header line. IMAP, Gmail API and Microsoft Graph. A letter sent from the send page or recorded with `sent` has no Message-ID on record, so a reply to it from another domain is still left for you to read. |
| Redrafts stay queued | Mail read from the inbox never marks a letter that was redrafted earlier in the same run as sent; the new letter stays on the send page. |
| Other names | An optional "other names" profile field: letters say "I am A, also known as B" and list each name; the forms page has a button for each. |
| Subject folding | No double space in a subject with accents on Python 3.8 to 3.12. |
| Plus addressing | `setup --plus WORD` (or the assistant's `plus_tag`): letters go from `you+WORD@` and ask each broker to reply to an address of its own, `you+broker@` (Reply-To and the letter text). The inbox reads To, Cc and Delivered-To (IMAP, Gmail API, Microsoft Graph): mail to a broker's own address, from a domain no other rule knows (such as the broker's contractor), names that broker's request and is listed for you. The word is easy to guess, so such mail changes nothing by itself: the upstream rules (the letter's thread, the reference from the broker's own domain) still decide. Add `you+WORD@` to your provider as a "send mail as" address: Gmail otherwise sends from your plain address (the Reply-To still works). Microsoft never sends from a plus address, so letters the tool sends there go from the mailbox, with the same Reply-To. Drafts and the send page keep `you+WORD@`: your mail app sends them from its own account. `setup --plus -` switches it off. |
| Archive read mail | `FDB_IMAP_ARCHIVE=yes` (off by default): with Gmail over IMAP, each mail the inbox step lists (acted on, or listed for you to read) leaves the inbox once it is read. Gmail removes its Inbox label, so it stays in All Mail with its other labels and nothing is deleted. The first run also archives the inbox mail that earlier runs read and that still names a request; a failed archive is tried again on the next run. Another IMAP server with the setting on stops at login with a message that names the setting. The Gmail API and Microsoft Graph ignore it. A mail you move back to the inbox is archived again on the next run. |

List them at any time with `git log --oneline --no-merges upstream/main..main`.

## Bring the fork level with upstream

```
fork/sync.sh            # merge upstream main, run the tests, push
fork/sync.sh --no-push  # a dry run: merge and test, then undo the merge
```

It starts from the fork's `main` on GitHub. It stops with a message and changes nothing on GitHub when:

- local `main` has commits that are not on GitHub (exit 1): a fix goes in through a pull request;
- the merge has a conflict (exit 2): it names the files, so you resolve it by hand on a branch;
- the tests fail after the merge (exit 3): fix them on a branch.

After the sync has moved local `main` to the fork's `main` on GitHub, each stop and the dry run put it back there. When local `main` has commits that are not on GitHub, the sync stops first and leaves `main` as it is.

It prints the upstream code changes since the last sync (the broker lists left out). Read them before you install the new version.

## Rules

- A fix goes in through a pull request into `main`, one commit for each fix. Merge it with a merge commit, so the fixes stay separate.
- A sync pushes its merge to `main` directly; it adds no change of its own.
- Never rebase or force-push `main`: installed copies pin its commits.
- GitHub Actions stay off in this fork: upstream's publish and list jobs need upstream's secrets. Run the tests locally (`python3 -m unittest`).
