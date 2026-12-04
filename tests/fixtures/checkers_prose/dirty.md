# Dirty sample

This line has an em—dash that must fail the no-dash lint.
This line has an en–dash that must also fail.
A bold-wrapped anchor **[Senator X](https://example.org/x)** renders plain in the builder.
A dead link [empty url]() and a [bad scheme](ftp://nope) should fail.
A bare URL like https://example.org/bare sits outside any markdown link.
