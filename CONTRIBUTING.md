# Contributing

Thank you for reading this far. The toolkit is small and its rules are few.

## Before you open a pull request

1. Open an issue first for anything beyond a fix, so the shape is agreed before the work.
2. Keep a pull request to one change. A fix is fix-sized: one regression test and the lines that make it pass.
3. Run the tests: `python3 -m pytest -q`. The checks in `.github/workflows/` run on every pull request, and
   two of them are absolute: no private codename and no graph identifier of the private instance anywhere in
   the tree. A pull request that trips either is closed, whatever else it carries.
4. Text files are UTF-8 with LF line endings. Names of real people and organizations belong in the synthetic
   demo graph only, never in a test, an example or a document.
5. Sign off every commit (below).

## The Developer Certificate of Origin

Every contribution is made under the Developer Certificate of Origin, version 1.1. By adding a line of the form

    Signed-off-by: Your Name <your.email@example.com>

to each commit (`git commit -s` adds it), you certify the following.

```
Developer Certificate of Origin
Version 1.1

Copyright (C) 2004, 2006 The Linux Foundation and its contributors.

Everyone is permitted to copy and distribute verbatim copies of this
license document, but changing it is not allowed.


Developer's Certificate of Origin 1.1

By making a contribution to this project, I certify that:

(a) The contribution was created in whole or in part by me and I
    have the right to submit it under the open source license
    indicated in the file; or

(b) The contribution is based upon previous work that, to the best
    of my knowledge, is covered under an appropriate open source
    license and I have the right under that license to submit that
    work with modifications, whether created in whole or in part
    by me, under the same open source license (unless I am
    permitted to submit under a different license), as indicated
    in the file; or

(c) The contribution was provided directly to me by some other
    person who certified (a), (b) or (c) and I have not modified
    it.

(d) I understand and agree that this project and the contribution
    are public and that a record of the contribution (including all
    personal information I submit with it, including my sign-off) is
    maintained indefinitely and may be redistributed consistent with
    this project or the open source license(s) involved.
```

A commit without a sign-off is not merged. Use a known identity, a name people know you by, and no anonymous
contributions. The sign-off is the record that you had the right to contribute what you did. If an employer
or agency has rights in your work, get its permission first.

## Licences

Documents, catalogue rows and pattern-library entries you contribute are licensed under CC BY 4.0
(`LICENSE-docs`). Everything else you contribute, code and skills included, is licensed under the Apache
License, Version 2.0 (`LICENSE`). `REUSE.toml` maps each path to its licence, and that map is what the
certificate above means by the license indicated in the file. Do not contribute code under a GPL licence: it
is never linked into the core.

## Review

One maintainer reviews every pull request (`GOVERNANCE.md`). Expect a first response within fourteen days.
A review asks for the test that shows the change, the record a claim rests on, and nothing that names a
person or an organization outside the demo graph.
