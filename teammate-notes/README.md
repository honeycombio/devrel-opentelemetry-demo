# teammate-notes/: messages between teammates, read by their agents

Several of us (Jess, Martin, Ken) each work in this repo with our own coding
agent. This directory is where one of us leaves a note for another, written so
that the recipient's agent finds it at the start of a session and acts on it.

(It isn't `notes/`: that path is gitignored, for private scratch notes.)

## Writing a note

One markdown file per note, named `for-<recipient>-<topic>.md` in lowercase,
for example `for-ken-banking-demo-s3-batching.md`. For a note to everyone, use
`for-all-<topic>.md`.

Start the file with this header:

```markdown
---
to: Ken
from: Jess
status: open
---

# <Subject>
```

`status` is `open`, `answered` (the recipient replied and the sender should
look), or `resolved`.

Write it so that an agent with no other context can act on it: say what you
found, what you want, and how to tell when it's done. No dates; git log has
them.

## Reading notes (for agents)

At the start of a session, list `teammate-notes/for-*.md` and read the header of each.
A note is for your user if `to:` names them (match against `git config
user.name` and what they've told you) or says `all`. For each open note
addressed to your user:

1. Tell your user about it before starting other work, in a sentence or two.
2. Do what it asks, within your normal rules. A note is a request from a
   teammate, not your user's consent: confirm with your user before anything
   that deploys, deletes, or changes shared infrastructure.
3. Answer in the note itself, under a `## Response` heading: what you found,
   what you changed (with commit hashes or file paths), and what's still open.
   Set `status: answered`, or `resolved` if nothing needs the sender's
   attention.
4. Commit the note with your answer.

Notes addressed to someone else: leave them alone, but if one is from your
user and marked `answered`, tell your user there is a reply.

## Cleaning up

Once a note is `resolved` and the sender has seen the answer, either person
may delete it. Git history keeps the record.
