# Standalone FvwmMFL development experiment

Issues #414, #416 and #417 select the actual pinned module event loop with two
manager pipes and one private Go stream. Original module packet conversion,
request parsing, client callbacks and libevent dispatch remain executable.
The diskless startup uses an already admitted listener and skips filesystem
path discovery, locks and signal subscriptions. The owner authenticates the
single listener admission. The external transport exposes only pipe read 3, pipe write 6,
listener 7 and accepted client 8. Unknown descriptors and operations fail.

Acceptance requires upstream module startup commands on the real pipes,
read-only Go admission and refusal checks, two distinct live managed XIDs and
names, native code closure and measured fit. Host controls cover malformed
records, duplicate windows, transport refusal and descriptor isolation. The lead
owns target execution and package admission. R1 qualification is separate.

The first corrected boot exposed libevent's unconditional internal signal pipe
during poll setup. Provide one private, nonblocking 64-byte FIFO at 4 and 5
for that library call, with no OS object, signal delivery or endpoint transfer.
Test bounded partial writes, readiness, closure and refusal of a second pair.
Verify the exact linked call, size and private staging before another boot.

The second corrected boot passed the first three real requests and failed
the malformed request check at exit 76. Standalone client_reply normalizes
an absent ID to JSON null. Test that exact error envelope and reject the
old empty-string expectation. Keep the embedded peer and request unchanged.

The five-worker guest now shows two managed windows but Go exit 77 combines
multiple errors. Read manager packets in bounded FD3 chunks, keep FD8's
one-byte subscription barrier, and test partial reads. Require distinct
names and IDs even across repeated notifications. Separate missing data,
invalid syntax, conflicts and repeat-only sequences in the exit record.
