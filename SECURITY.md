# Security

Hallnotes runs on your own computer. Its server listens only on your machine and is meant to read and write only inside
the recordings folder you chose, apart from its own settings and cache.

What the server does to keep to that:
- Every path from the page, and every file a project names, must be inside the recordings folder (or the recording's
  `hallnotes` folder); the exported files' name can't name a folder.
- It answers only its own page: requests that a browser marks as coming from another website are refused, so a page
  you visit can't use it. It refuses to listen on a network address unless started with `--allow-network`.
- Settings far outside what any recording needs (a 100 000 s reverb, a huge analysis window) are refused before any
  work starts (`hallnotes/limits.py`), and requests over 50 MB are refused.
- The render cache is capped (20 GB, `$HALLNOTES_CACHE_MAX_GB`), the least recently used results going first.
- The public demo also keeps each visitor's previews short and few, and all visitors' files within 2 GB.

Please report a way around that, or any other vulnerability, through the
[private report form](https://github.com/sstewart-architect/hallnotes/security/advisories/new) rather than a public issue. Include the version, your system and the steps to
reproduce it.

Hallnotes has one maintainer, who aims to reply within a week or so. Fixes go into the latest release; older versions
aren't patched.
